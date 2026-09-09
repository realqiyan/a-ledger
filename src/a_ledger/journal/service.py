"""One historical write path for posting, corrections and read-only previews."""

from dataclasses import asdict
from itertools import count

from ..errors import InvalidInput, PreviewStale
from ..reservations.rules import validate_coverage
from ..storage.transaction import operation, require_transaction
from ..storage.sqlite.base import identity, now
from ..storage.sqlite.journal_read import snapshot
from ..storage.sqlite.journal_write import append
from ..storage.sqlite.projections import read_projection
from ..storage.sqlite.receipts import find, read_batch_result, save
from ..storage.sqlite.reservation_read import active_reservations
from .calculation import replay
from .normalization import batch_payload, digest
from .planning import plan
from .results import BatchResult, JournalPreview, PreviewGuard
from ..domain.journal import JournalBatch, Post


def guard(state, input_digest):
    return PreviewGuard(digest((state.store_epoch, state.engine_version, state.portfolio_id,
                               state.state_token, input_digest)))


class Journal:
    def __init__(self, connection):
        self._connection = connection

    def preview(self, batch: JournalBatch) -> JournalPreview:
        require_transaction(self._connection)
        if not isinstance(batch, JournalBatch):
            raise InvalidInput("preview requires a JournalBatch")
        payload = batch_payload(batch)
        state = snapshot(self._connection, batch.portfolio_id)
        before = read_projection(self._connection, state)
        counter = count()
        planned = plan(batch, state, lambda: f"pending:{next(counter)}", "pending")
        after = replay(planned.effective) if planned.appended else before
        if any(not isinstance(item, Post) for item in batch.actions):
            validate_coverage(active_reservations(self._connection, batch.portfolio_id), after)
        return JournalPreview(digest(payload), guard(state, digest(payload)), planned.effects, before, after)

    def execute(self, batch: JournalBatch, *, expected: PreviewGuard | None = None) -> BatchResult:
        if not isinstance(batch, JournalBatch):
            raise InvalidInput("execute requires a JournalBatch")
        payload = batch_payload(batch)
        input_digest = digest(payload)
        with operation(self._connection):
            receipt = find(self._connection, batch.portfolio_id, batch.command,
                           request_digest=input_digest, capability="journal")
            if receipt is not None:
                return read_batch_result(receipt)
            state = snapshot(self._connection, batch.portfolio_id)
            correction = any(not isinstance(item, Post) for item in batch.actions)
            if (correction or expected is not None) and expected != guard(state, input_digest):
                raise PreviewStale("accounting state or submitted inputs changed; preview again")
            planned = plan(batch, state, identity, now())
            if planned.appended:
                projection = replay(planned.effective)
                if correction:
                    validate_coverage(active_reservations(self._connection, batch.portfolio_id), projection)
                append(self._connection, batch, planned, projection)
            result = BatchResult(batch.portfolio_id, batch.command, planned.items)
            save(self._connection, batch.portfolio_id, batch.command, "journal", payload, asdict(result))
            return result

    def get_command_result(self, portfolio_id, command) -> BatchResult | None:
        require_transaction(self._connection)
        receipt = find(self._connection, portfolio_id, command, capability="journal")
        return read_batch_result(receipt) if receipt is not None else None

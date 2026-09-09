"""A detached accounting snapshot consumed by journal planning."""

from dataclasses import dataclass

from ..domain.records import TransactionRecord
from ..domain.projection import ReplayTransaction


@dataclass(frozen=True, slots=True)
class Snapshot:
    portfolio_id: str
    currency: str
    status: str
    state_token: str
    journal_token: str
    store_epoch: str
    engine_version: str
    transactions: tuple[TransactionRecord, ...]
    source_digests: dict[str, str]
    account_ids: frozenset[str]

    @property
    def effective(self) -> tuple[TransactionRecord, ...]:
        reversed_ids = {item.reverses_transaction_id for item in self.transactions if item.kind == "REVERSAL"}
        return tuple(item for item in self.transactions if item.kind == "POSTED" and item.transaction_id not in reversed_ids)

    def replay_inputs(self) -> tuple[ReplayTransaction, ...]:
        return tuple(to_replay(item, self.currency) for item in self.effective)


def to_replay(record: TransactionRecord, currency: str) -> ReplayTransaction:
    return ReplayTransaction(
        record.portfolio_id, currency, record.root_transaction_id, record.transaction_id,
        record.ordering_key, record.accounting_input(), tuple(item.posting_id for item in record.postings),
    )

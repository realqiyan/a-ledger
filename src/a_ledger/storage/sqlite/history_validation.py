"""Read-only semantic validation of immutable facts and derived accounting."""

from dataclasses import asdict

from sqlalchemy import select, update

from ...errors import CorruptHistory
from ...journal.calculation import replay
from ...serialization import digest
from ...reservations.rules import validate_coverage
from .audit_evidence import validate_retained_history
from .base import identity
from .core_models import PortfolioRow
from .journal_read import snapshot
from .projections import persist, read_projection
from .receipts import validate_receipts
from .reservation_read import active_reservations


def validate_facts(state):
    transactions = {item.transaction_id: item for item in state.transactions}
    lot_owners, logical_lots = {}, {}
    reversed_ids = {item.reverses_transaction_id for item in state.transactions if item.kind == "REVERSAL"}
    for transaction in state.transactions:
        if transaction.kind == "POSTED" and transaction.history_note:
            if (transaction.transaction_id not in reversed_ids or transaction.occurred_at is not None
                    or transaction.sequence is not None or transaction.legacy_source is None
                    or any(item.lot is not None for item in transaction.postings)):
                raise CorruptHistory("incomplete historical input must remain reversed and annotated")
            continue
        if transaction.kind == "POSTED":
            facts = transaction.accounting_input()
            if transaction.transaction_id == transaction.root_transaction_id:
                if digest(asdict(facts)) != state.source_digests[transaction.transaction_id]:
                    raise CorruptHistory("root input digest disagrees with immutable accounting facts")
            for posting in transaction.postings:
                if posting.lot and posting.lot.lot_id:
                    owner = transaction.root_transaction_id, posting.posting_key
                    if lot_owners.setdefault(posting.lot.lot_id, owner) != owner:
                        raise CorruptHistory("historical lot identity has conflicting owners")
                    if logical_lots.setdefault(owner, posting.lot.lot_id) != posting.lot.lot_id:
                        raise CorruptHistory("logical posting changes its stable lot identity")
        else:
            original = transactions.get(transaction.reverses_transaction_id)
            if original is None or original.kind != "POSTED":
                raise CorruptHistory("reversal target is missing or is not POSTED")
            if tuple(item.reverses_posting_id for item in transaction.postings) != tuple(item.posting_id for item in original.postings):
                raise CorruptHistory("reversal does not cover every target posting in order")
            for before, after in zip(original.postings, transaction.postings, strict=True):
                if ((after.account_id, after.posting_key, after.ordinal, after.instrument_code, after.price)
                        != (before.account_id, before.posting_key, before.ordinal, before.instrument_code, before.price)
                        or after.amount_minor != -before.amount_minor or after.quantity_delta != -before.quantity_delta
                        or after.lot is not None):
                    raise CorruptHistory("reversal posting is not the exact accounting negation")


def _validated_replay(connection, portfolio_id):
    state = snapshot(connection, portfolio_id)
    validate_facts(state)
    return state, replay(state.replay_inputs())


def validate_full(connection):
    validate_retained_history(connection)
    validate_receipts(connection)
    for portfolio_id in connection.scalars(select(PortfolioRow.portfolio_id)):
        state, expected = _validated_replay(connection, portfolio_id)
        validate_coverage(active_reservations(connection, portfolio_id), expected)
        actual = read_projection(connection, state)
        if ({key: value for key, value in actual.account_balances.items() if value}
                != {key: value for key, value in expected.account_balances.items() if value}):
            raise CorruptHistory("physical journal balances disagree with effective accounting", portfolio_id=portfolio_id)
        if (actual.acquisitions, actual.remaining_lots, actual.consumptions) != (
            expected.acquisitions, expected.remaining_lots, expected.consumptions,
        ):
            raise CorruptHistory("lot projections disagree with immutable accounting facts", portfolio_id=portfolio_id)


def rebuild(connection, portfolio_ids):
    validate_retained_history(connection)
    validate_receipts(connection)
    for portfolio_id in dict.fromkeys(portfolio_ids):
        state, projection = _validated_replay(connection, portfolio_id)
        persist(connection, portfolio_id, projection)
        connection.execute(update(PortfolioRow).where(PortfolioRow.portfolio_id == portfolio_id).values(
            projection_token=state.journal_token, state_token=identity(),
        ))

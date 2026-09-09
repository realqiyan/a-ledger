"""Append immutable journal facts and publish both projections atomically."""

from sqlalchemy import func, insert, select, update

from ...validation import integer, occurrence_order
from .base import identity
from .codec import posting_values
from .core_models import PortfolioRow, PostingRow, TransactionRow
from .projections import persist
from .receipts import audit


def append(connection, batch, plan, projection):
    if not plan.appended:
        return
    record_order = connection.scalar(select(func.coalesce(func.max(TransactionRow.record_order), 0)))
    transactions, postings = [], []
    for record in plan.appended:
        record_order = integer(record_order + 1, "journal record order", minimum=1)
        is_root = record.transaction_id == record.root_transaction_id
        transactions.append(dict(
            transaction_id=record.transaction_id, portfolio_id=record.portfolio_id,
            root_transaction_id=record.root_transaction_id, kind=record.kind,
            reverses_transaction_id=record.reverses_transaction_id,
            replaces_transaction_id=record.replaces_transaction_id, event_code=record.event_code,
            business_date=record.business_date, occurred_at=record.occurred_at,
            occurred_order=occurrence_order(record.occurred_at), sequence=record.sequence,
            ordering_key=record.ordering_key, source_namespace=record.source.namespace if is_root else None,
            source_key=record.source.key if is_root else None,
            input_digest=plan.source_digests.get(record.transaction_id), reason=record.reason,
            recorded_at=record.recorded_at, record_order=record_order,
        ))
        for posting in record.postings:
            values = posting_values(posting.posting_id, record.portfolio_id, record.transaction_id,
                                    posting.ordinal, posting, record.recorded_at)
            values["reverses_posting_id"] = posting.reverses_posting_id
            postings.append(values)
    connection.execute(insert(TransactionRow.__table__), transactions)
    connection.execute(insert(PostingRow.__table__), postings)
    persist(connection, batch.portfolio_id, projection)
    token = identity()
    connection.execute(update(PortfolioRow).where(PortfolioRow.portfolio_id == batch.portfolio_id).values(
        journal_token=token, projection_token=token, state_token=identity(),
    ))
    for record in plan.appended:
        audit(connection, batch.portfolio_id, "TRANSACTION_RECORDED", "TRANSACTION", record.transaction_id,
              batch.command, {"kind": record.kind, "root_transaction_id": record.root_transaction_id,
                              "reverses_transaction_id": record.reverses_transaction_id,
                              "replaces_transaction_id": record.replaces_transaction_id}, record.reason)

"""Journal facts and a coherent planning snapshot; no repair or replay on reads."""

from sqlalchemy import select

from ...errors import CorruptHistory, NotFound, SchemaMismatch
from ...journal.state import Snapshot
from ...domain.journal import SourceIdentity
from ...domain.records import TransactionRecord
from .codec import read_posting
from .control_models import StoreStateRow
from .core_models import AccountRow, PortfolioRow, PostingRow, TransactionRow
from .schema import ENGINE_VERSION, SCHEMA_VERSION
from .query_expressions import membership, scoped



def read_transactions(connection, portfolio_id, transaction_ids=None) -> tuple[TransactionRecord, ...]:
    if transaction_ids is not None and not transaction_ids:
        return ()
    table = TransactionRow.__table__
    root = table.alias("origin")
    scope = (portfolio_id,) if isinstance(portfolio_id, str) else tuple(portfolio_id)
    statement = select(table, root.c.source_namespace.label("origin_namespace"), root.c.source_key.label("origin_key")).join(
        root, table.c.root_transaction_id == root.c.transaction_id,
    ).where(scoped(table.c.portfolio_id, scope))
    postings = select(PostingRow.__table__).where(scoped(PostingRow.portfolio_id, scope))
    if transaction_ids is not None:
        statement = statement.where(membership(table.c.transaction_id, transaction_ids))
        postings = postings.where(membership(PostingRow.transaction_id, transaction_ids))
    rows = connection.execute(statement.order_by(table.c.record_order)).mappings().all()
    grouped = {}
    for row in connection.execute(postings.order_by(PostingRow.transaction_id, PostingRow.ordinal)).mappings():
        grouped.setdefault(row["transaction_id"], []).append(read_posting(row))
    records = []
    for row in rows:
        legs = tuple(grouped.get(row["transaction_id"], ()))
        if not legs or tuple(item.ordinal for item in legs) != tuple(range(len(legs))) or sum(item.amount_minor for item in legs):
            raise CorruptHistory("transaction postings are incomplete or unbalanced", transaction_id=row["transaction_id"])
        records.append(TransactionRecord(
            row["transaction_id"], row["portfolio_id"], row["root_transaction_id"], row["kind"],
            row["reverses_transaction_id"], row["replaces_transaction_id"],
            SourceIdentity(row["origin_namespace"], row["origin_key"]), row["event_code"],
            row["business_date"], row["occurred_at"], row["sequence"], row["ordering_key"], row["reason"],
            row["recorded_at"], legs, row["history_note"],
            SourceIdentity(row["legacy_source_namespace"], row["legacy_source_key"])
            if row["legacy_source_namespace"] is not None else None,
        ))
    return tuple(records)


def snapshot(connection, portfolio_id: str) -> Snapshot:
    portfolio = connection.execute(select(PortfolioRow.__table__).where(PortfolioRow.portfolio_id == portfolio_id)).mappings().first()
    if portfolio is None:
        raise NotFound("portfolio does not exist", portfolio_id=portfolio_id)
    state = connection.execute(select(StoreStateRow.__table__)).mappings().one_or_none()
    if state is None or state["schema_version"] != SCHEMA_VERSION or state["engine_version"] != ENGINE_VERSION:
        raise SchemaMismatch("unsupported ledger storage or engine contract")
    return Snapshot(
        portfolio_id, portfolio["currency"], portfolio["status"], portfolio["state_token"], portfolio["journal_token"],
        state["store_epoch"], state["engine_version"], read_transactions(connection, portfolio_id),
        dict(connection.execute(select(TransactionRow.transaction_id, TransactionRow.input_digest).where(
            TransactionRow.portfolio_id == portfolio_id, TransactionRow.transaction_id == TransactionRow.root_transaction_id,
        )).all()),
        frozenset(connection.scalars(select(AccountRow.account_id).where(AccountRow.portfolio_id == portfolio_id))),
    )

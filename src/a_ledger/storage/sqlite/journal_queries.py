"""One journal filter definition for global pagination and complete summaries."""

from sqlalchemy import func, select

from ...errors import InvalidInput
from ...queries.results import JournalRow, JournalSummary, Page
from ...validation import calendar_date, identifier
from .core_models import PostingRow, TransactionRow
from .journal_read import read_transactions
from .query_expressions import effective, last_posted, membership, page_bounds, scoped


def portfolio_scope(portfolio_id, portfolio_ids):
    if (portfolio_id is None) == (portfolio_ids is None):
        raise InvalidInput("provide exactly one portfolio identity or an explicit portfolio set")
    if isinstance(portfolio_ids, (str, bytes)):
        raise InvalidInput("portfolio_ids must be a collection of complete identities")
    values = (portfolio_id,) if portfolio_ids is None else tuple(dict.fromkeys(portfolio_ids))
    for value in values:
        identifier(value, "portfolio identity")
    return values


def filtered_statement(scope, *, include_reversed=False, root_transaction_ids=None,
                       transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                       date_from=None, date_to=None):
    table = TransactionRow.__table__
    statement = select(table.c.transaction_id, effective(table).label("is_active")).where(
        scoped(table.c.portfolio_id, scope), last_posted(table) if include_reversed else effective(table),
    )
    for column, values in ((table.c.root_transaction_id, root_transaction_ids),
                           (table.c.transaction_id, transaction_ids), (table.c.event_code, event_codes)):
        if values is not None:
            statement = statement.where(membership(column, values))
    if date_from is not None:
        statement = statement.where(table.c.business_date >= calendar_date(date_from))
    if date_to is not None:
        statement = statement.where(table.c.business_date <= calendar_date(date_to))
    if account_ids is not None or instrument_codes is not None:
        legs = select(PostingRow.posting_id).where(PostingRow.transaction_id == table.c.transaction_id)
        if account_ids is not None:
            legs = legs.where(membership(PostingRow.account_id, account_ids))
        if instrument_codes is not None:
            legs = legs.where(membership(PostingRow.instrument_code, instrument_codes))
        statement = statement.where(legs.exists())
    return statement


def list_journal(connection, scope, *, limit=100, offset=0, **filters):
    page_bounds(limit, offset)
    table = TransactionRow.__table__
    statement = filtered_statement(scope, **filters)
    total = connection.scalar(select(func.count()).select_from(statement.subquery()))
    selected = connection.execute(statement.order_by(
        table.c.business_date.desc(), table.c.occurred_order.desc(), table.c.sequence.desc(),
        table.c.ordering_key.desc(), table.c.portfolio_id.desc(),
    ).limit(limit).offset(offset)).all()
    records = {item.transaction_id: item for item in read_transactions(connection, scope, tuple(row[0] for row in selected))}
    return Page(tuple(JournalRow(records[identity].root_transaction_id, "ACTIVE" if active else "REVERSED", records[identity])
                      for identity, active in selected), total, limit, offset)


def journal_summary(connection, scope, **filters):
    source = filtered_statement(scope, **filters).subquery()
    roots = select(func.count()).select_from(source).scalar_subquery()
    postings = select(func.count()).select_from(PostingRow.__table__).join(
        source, PostingRow.transaction_id == source.c.transaction_id,
    ).scalar_subquery()
    row = connection.execute(select(roots, postings)).one()
    return JournalSummary(*row)

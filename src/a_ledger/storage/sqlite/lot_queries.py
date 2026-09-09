"""Current lot and consumption reads from the two checked projections."""

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from ...domain.projection import Consumption, ProjectionLot
from ...queries.results import ConsumptionTotals, Page
from ...errors import NumericRangeError
from ...validation import integer
from .core_models import PostingRow, TransactionRow
from .projection_models import ConsumptionRow, LotBalanceRow
from .projections import require_fresh
from .query_expressions import membership, page_bounds


def lot_statement(portfolio_id, *, account_ids=None, instrument_codes=None, lot_ids=None, include_closed=False):
    statement = select(LotBalanceRow.__table__, TransactionRow.occurred_at, PostingRow.posting_key,
                       PostingRow.ordinal.label("posting_ordinal")).join(
        TransactionRow, LotBalanceRow.opening_transaction_id == TransactionRow.transaction_id,
    ).join(PostingRow, LotBalanceRow.opening_posting_id == PostingRow.posting_id).where(
        LotBalanceRow.portfolio_id == portfolio_id,
    )
    for column, values in ((LotBalanceRow.account_id, account_ids), (LotBalanceRow.instrument_code, instrument_codes),
                           (LotBalanceRow.lot_id, lot_ids)):
        if values is not None:
            statement = statement.where(membership(column, values))
    if not include_closed:
        statement = statement.where(LotBalanceRow.remaining_quantity != 0)
    return statement


def lot_value(row):
    return ProjectionLot(
        row["lot_id"], row["portfolio_id"], row["account_id"], row["instrument_code"], row["root_transaction_id"],
        row["opening_transaction_id"], row["opening_posting_id"], row["posting_key"], row["business_date"],
        row["occurred_at"], row["sequence"], row["ordering_key"], row["remaining_quantity"],
        row["remaining_amount_minor"], row["remaining_fee_minor"], row["original_quantity"],
        row["original_amount_minor"], row["original_fee_minor"], row["price_scaled"], row["price_scale"],
        row["rounding"], row["fee_rounding"], row["fee_basis"], bool(row["cost_includes_fee"]),
    )


def ordered_lots(statement):
    return statement.order_by(LotBalanceRow.business_date, LotBalanceRow.occurred_order, LotBalanceRow.sequence,
                              LotBalanceRow.ordering_key, PostingRow.ordinal)


def all_lots(connection, portfolio_id, **filters):
    require_fresh(connection, portfolio_id)
    return tuple(lot_value(row) for row in connection.execute(ordered_lots(lot_statement(portfolio_id, **filters))).mappings())


def list_lots(connection, portfolio_id, *, limit=100, offset=0, **filters):
    require_fresh(connection, portfolio_id)
    page_bounds(limit, offset)
    statement = lot_statement(portfolio_id, **filters)
    total = connection.scalar(select(func.count()).select_from(statement.subquery()))
    rows = connection.execute(ordered_lots(statement).limit(limit).offset(offset)).mappings()
    return Page(tuple(lot_value(row) for row in rows), total, limit, offset)


def consumption_statement(portfolio_id, *, closing_transaction_ids=None, closing_root_transaction_ids=None,
                          opening_transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                          date_from=None, date_to=None):
    from ...validation import calendar_date
    closing_posting = PostingRow.__table__.alias("closing_posting")
    opening_posting = PostingRow.__table__.alias("opening_posting")
    closing = TransactionRow.__table__.alias("closing")
    statement = select(
        ConsumptionRow.__table__, closing_posting.c.posting_key.label("closing_posting_key"),
        opening_posting.c.posting_key.label("opening_posting_key"),
        closing.c.business_date.label("closing_date"), closing.c.occurred_order.label("closing_time"),
        closing.c.sequence.label("closing_sequence"), closing.c.ordering_key.label("closing_order"),
        closing_posting.c.ordinal.label("posting_ordinal"),
    ).join(closing_posting, ConsumptionRow.closing_posting_id == closing_posting.c.posting_id).join(
        opening_posting, ConsumptionRow.opening_posting_id == opening_posting.c.posting_id,
    ).join(closing, ConsumptionRow.closing_transaction_id == closing.c.transaction_id).where(
        ConsumptionRow.portfolio_id == portfolio_id,
    )
    for column, values in (
        (ConsumptionRow.closing_transaction_id, closing_transaction_ids),
        (ConsumptionRow.closing_root_transaction_id, closing_root_transaction_ids),
        (ConsumptionRow.opening_transaction_id, opening_transaction_ids),
        (closing_posting.c.account_id, account_ids), (closing_posting.c.instrument_code, instrument_codes),
        (closing.c.event_code, event_codes),
    ):
        if values is not None:
            statement = statement.where(membership(column, values))
    if date_from is not None:
        statement = statement.where(closing.c.business_date >= calendar_date(date_from))
    if date_to is not None:
        statement = statement.where(closing.c.business_date <= calendar_date(date_to))
    return statement


def consumptions(connection, portfolio_id, *, limit=100, offset=0, **filters):
    require_fresh(connection, portfolio_id)
    page_bounds(limit, offset)
    source = consumption_statement(portfolio_id, **filters).subquery()
    total = connection.scalar(select(func.count()).select_from(source))
    rows = connection.execute(select(source).order_by(source.c.closing_date, source.c.closing_time,
        source.c.closing_sequence, source.c.closing_order, source.c.posting_ordinal, source.c.ordinal,
    ).limit(limit).offset(offset)).mappings()
    fields = Consumption.__dataclass_fields__
    return Page(tuple(Consumption(**{name: row[name] for name in fields}) for row in rows), total, limit, offset)


def consumption_totals(connection, portfolio_id, *, by_transaction=False, **filters):
    require_fresh(connection, portfolio_id)
    source = consumption_statement(portfolio_id, **filters).subquery()
    fields = ("quantity", "open_amount_minor", "close_amount_minor", "open_fee_minor", "close_fee_minor")
    statement = select(func.count().label("match_count"), *(
        func.coalesce(func.sum(source.c[field]), 0).label(field) for field in fields
    ))
    if by_transaction:
        statement = statement.add_columns(source.c.closing_transaction_id).group_by(source.c.closing_transaction_id)
    try:
        result = {}
        for row in connection.execute(statement).mappings():
            components = tuple(integer(row[field], field) for field in ("match_count", *fields))
            totals = ConsumptionTotals(*components, integer(-sum(components[2:]), "realized P&L"))
            if not by_transaction:
                return totals
            result[row["closing_transaction_id"]] = totals
        return result
    except OperationalError as exc:
        if "integer overflow" in str(exc.orig):
            raise NumericRangeError("consumption aggregate exceeds the supported integer range") from exc
        raise

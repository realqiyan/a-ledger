"""Bulk replacement of disposable lot results; immutable facts stay untouched."""

from dataclasses import asdict, replace

from sqlalchemy import delete, func, insert, select

from ...errors import CorruptHistory, ProjectionUnavailable
from ...domain.projection import AccountingProjection, Consumption, ProjectionLot
from ...validation import integer, occurrence_order
from .core_models import PortfolioRow, PostingRow
from .projection_models import ConsumptionRow, LotBalanceRow


def persist(connection, portfolio_id: str, projection: AccountingProjection) -> None:
    connection.execute(delete(ConsumptionRow).where(ConsumptionRow.portfolio_id == portfolio_id))
    connection.execute(delete(LotBalanceRow).where(LotBalanceRow.portfolio_id == portfolio_id))
    remaining = {item.lot_id: item for item in projection.remaining_lots}
    lots = []
    for original in projection.acquisitions:
        data = asdict(original)
        current = remaining.get(original.lot_id)
        data.pop("posting_key")
        data["occurred_order"] = occurrence_order(data.pop("occurred_at"))
        data.pop("quantity")
        data.pop("amount_minor")
        data.pop("fee_minor")
        data.update(
            remaining_quantity=current.quantity if current else 0,
            remaining_amount_minor=current.amount_minor if current else 0,
            remaining_fee_minor=current.fee_minor if current else 0,
            cost_includes_fee=int(original.cost_includes_fee),
        )
        lots.append(data)
    if lots:
        connection.execute(insert(LotBalanceRow.__table__), lots)
    consumptions = []
    for item in projection.consumptions:
        data = asdict(item)
        data.pop("closing_posting_key")
        data.pop("opening_posting_key")
        consumptions.append(data)
    if consumptions:
        connection.execute(insert(ConsumptionRow.__table__), consumptions)


def require_fresh(connection, portfolio_id: str) -> None:
    tokens = connection.execute(select(PortfolioRow.journal_token, PortfolioRow.projection_token).where(
        PortfolioRow.portfolio_id == portfolio_id,
    )).one_or_none()
    if tokens is None or tokens[0] != tokens[1]:
        raise ProjectionUnavailable("lot projection is not current", portfolio_id=portfolio_id)


def lot_value(row):
    if not row["remaining_quantity"] and (row["remaining_amount_minor"] or row["remaining_fee_minor"]):
        raise CorruptHistory("fully consumed lot has residual value", lot_id=row["lot_id"])
    return ProjectionLot(
        row["lot_id"], row["portfolio_id"], row["account_id"], row["instrument_code"], row["root_transaction_id"],
        row["opening_transaction_id"], row["opening_posting_id"], row["posting_key"], row["business_date"],
        row["occurred_at"], row["sequence"], row["ordering_key"], row["remaining_quantity"],
        row["remaining_amount_minor"], row["remaining_fee_minor"], row["original_quantity"],
        row["original_amount_minor"], row["original_fee_minor"], row["price_scaled"], row["price_scale"],
        row["rounding"], row["fee_rounding"], row["fee_basis"], bool(row["cost_includes_fee"]),
    )


def read_projection(connection, snapshot) -> AccountingProjection:
    require_fresh(connection, snapshot.portfolio_id)
    facts = {item.transaction_id: item for item in snapshot.transactions}
    postings = {item.posting_id: item for transaction in facts.values() for item in transaction.postings}
    original, remaining = [], []
    statement = select(LotBalanceRow.__table__).where(LotBalanceRow.portfolio_id == snapshot.portfolio_id).order_by(
        LotBalanceRow.business_date, LotBalanceRow.occurred_order, LotBalanceRow.sequence, LotBalanceRow.ordering_key,
        LotBalanceRow.opening_posting_id,
    )
    # The final posting tie breaker must follow the journal ordinal, not UUIDs.
    rows = connection.execute(statement).mappings().all()
    rows.sort(key=lambda row: (row["business_date"], row["occurred_order"], row["sequence"], row["ordering_key"],
                              postings[row["opening_posting_id"]].ordinal))
    for row in rows:
        transaction = facts[row["opening_transaction_id"]]
        lot = lot_value(dict(row, occurred_at=transaction.occurred_at,
                             posting_key=postings[row["opening_posting_id"]].posting_key))
        original.append(replace(lot, quantity=lot.original_quantity, amount_minor=lot.original_amount_minor,
                                fee_minor=lot.original_fee_minor))
        if lot.quantity:
            remaining.append(lot)
    rows = connection.execute(select(ConsumptionRow.__table__).where(
        ConsumptionRow.portfolio_id == snapshot.portfolio_id,
    )).mappings().all()
    rows.sort(key=lambda row: (
        facts[row["closing_transaction_id"]].business_date,
        occurrence_order(facts[row["closing_transaction_id"]].occurred_at),
        facts[row["closing_transaction_id"]].sequence, facts[row["closing_transaction_id"]].ordering_key,
        postings[row["closing_posting_id"]].ordinal, row["ordinal"],
    ))
    consumptions = tuple(Consumption(
        **row, closing_posting_key=postings[row["closing_posting_id"]].posting_key,
        opening_posting_key=postings[row["opening_posting_id"]].posting_key,
    ) for row in rows)
    # Python integer accumulation avoids SQLite SUM's intermediate overflow when
    # very large original/reversal components cancel to a supported net balance.
    balances = {}
    for transaction in snapshot.transactions:
        for posting in transaction.postings:
            balances[posting.account_id] = balances.get(posting.account_id, 0) + posting.amount_minor
    for amount in balances.values():
        integer(amount, "account balance")
    return AccountingProjection(balances, tuple(original), tuple(remaining), consumptions)

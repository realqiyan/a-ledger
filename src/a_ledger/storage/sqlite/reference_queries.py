"""Validate external references using SDK-owned identities and relationships."""

from collections import defaultdict

from sqlalchemy import literal, select

from ...queries.contracts import LedgerReference, ReferenceValidation
from ...errors import InvalidInput
from ...validation import identifier
from .control_models import ReservationRow
from .core_models import AccountRow, PortfolioRow, PostingRow, TransactionRow
from .query_expressions import membership


def statement(kind):
    root, transaction, account = literal(None), literal(None), literal(None)
    if kind == "PORTFOLIO":
        model, identity = PortfolioRow, PortfolioRow.portfolio_id
    elif kind == "ACCOUNT":
        model, identity, account = AccountRow, AccountRow.account_id, AccountRow.account_id
    elif kind in {"ROOT", "TRANSACTION"}:
        model, identity = TransactionRow, TransactionRow.transaction_id
        root, transaction = TransactionRow.root_transaction_id, TransactionRow.transaction_id
    elif kind in {"POSTING", "LOT"}:
        model = PostingRow
        identity = PostingRow.posting_id if kind == "POSTING" else PostingRow.lot_id
        root, transaction, account = TransactionRow.root_transaction_id, PostingRow.transaction_id, PostingRow.account_id
    elif kind == "RESERVATION":
        model, identity, account = ReservationRow, ReservationRow.reservation_id, ReservationRow.account_id
    else:
        raise InvalidInput("unknown ledger reference kind", kind=kind)
    query = select(identity.label("identity"), model.portfolio_id, root.label("root_transaction_id"),
                   transaction.label("transaction_id"), account.label("account_id"))
    if kind in {"POSTING", "LOT"}:
        query = query.join(TransactionRow, PostingRow.transaction_id == TransactionRow.transaction_id)
    return query, identity


def validate_references(connection, references):
    references = tuple(references)
    grouped = defaultdict(list)
    for reference in references:
        if not isinstance(reference, LedgerReference):
            raise InvalidInput("reference validation requires LedgerReference values")
        identifier(reference.identity, "referenced identity")
        identifier(reference.portfolio_id, "referenced portfolio")
        grouped[reference.kind].append(reference)
    rows_by_kind = {}
    for kind, group in grouped.items():
        query, identity = statement(kind)
        rows = connection.execute(query.where(membership(identity, (item.identity for item in group)))).mappings()
        by_identity = defaultdict(list)
        for row in rows:
            by_identity[row["identity"]].append(row)
        rows_by_kind[kind] = by_identity
    results = []
    for reference in references:
        rows = rows_by_kind[reference.kind].get(reference.identity, ())
        if not rows:
            problem = "not_found"
        elif not any(row["portfolio_id"] == reference.portfolio_id for row in rows):
            problem = "scope_mismatch"
        elif reference.kind == "ROOT" and not any(row["root_transaction_id"] == reference.identity for row in rows):
            problem = "not_root"
        else:
            matches = [row for row in rows if row["portfolio_id"] == reference.portfolio_id and all(
                getattr(reference, field) is None or getattr(reference, field) == row[field]
                for field in ("root_transaction_id", "transaction_id", "account_id")
            )]
            problem = None if matches else "relationship_mismatch"
        results.append(ReferenceValidation(reference, problem is None, problem))
    return tuple(results)

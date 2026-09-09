"""Pure complete-history replay with explicit lot and fee policies."""

from dataclasses import replace
from typing import Sequence

from ..errors import InvalidInput, LedgerError, ScopeMismatch
from ..validation import identifier, integer, occurrence, occurrence_order
from ..domain.projection import AccountingProjection, Consumption, ProjectionLot, ReplayTransaction
from ..domain.journal import TransactionInput


class InsufficientLots(LedgerError):
    code = "insufficient_lots"


def allocate(amount: int, quantity: int, total: int, rounding: str) -> int:
    if total <= 0 or quantity < 0 or quantity > total:
        raise InvalidInput("invalid allocation quantity")
    if rounding not in {"FLOOR", "HALF_EVEN"}:
        raise InvalidInput("unknown allocation rounding")
    if quantity == total:
        return amount
    numerator = amount * quantity
    if rounding == "FLOOR":
        return numerator // total
    quotient, remainder = divmod(abs(numerator), total)
    if remainder * 2 > total or (remainder * 2 == total and quotient % 2):
        quotient += 1
    return -quotient if numerator < 0 else quotient


def ordering(transaction: ReplayTransaction) -> tuple:
    facts = transaction.facts
    return facts.business_date, occurrence_order(facts.occurred_at), facts.sequence, transaction.ordering_key


def validate_scope(transactions: Sequence[ReplayTransaction]) -> None:
    roots, exact_ids, posting_ids, ordering_keys = set(), set(), set(), set()
    scopes, time_modes, currencies, lot_owners = {}, {}, {}, {}
    for transaction in transactions:
        if not isinstance(transaction, ReplayTransaction):
            raise InvalidInput("replay requires ReplayTransaction values")
        if not isinstance(transaction.facts, TransactionInput):
            raise InvalidInput("replay requires validated transaction facts")
        for field in ("portfolio_id", "currency", "root_transaction_id", "transaction_id", "ordering_key"):
            identifier(getattr(transaction, field), field)
        if transaction.root_transaction_id in roots or transaction.transaction_id in exact_ids:
            raise InvalidInput("replay requires exactly one effective transaction per root")
        roots.add(transaction.root_transaction_id)
        exact_ids.add(transaction.transaction_id)
        key = transaction.portfolio_id, transaction.ordering_key
        if key in ordering_keys:
            raise InvalidInput("duplicate portfolio ordering key")
        ordering_keys.add(key)
        if currencies.setdefault(transaction.portfolio_id, transaction.currency) != transaction.currency:
            raise ScopeMismatch("a portfolio has exactly one currency")
        if len(transaction.posting_ids) != len(transaction.facts.postings):
            raise InvalidInput("posting identities must cover all accounting legs")
        aware = occurrence(transaction.facts.occurred_at).tzinfo is not None
        if time_modes.setdefault(transaction.portfolio_id, aware) != aware:
            raise InvalidInput("a portfolio cannot mix timezone-aware and naive occurrence times")
        for posting, posting_id in zip(transaction.facts.postings, transaction.posting_ids, strict=True):
            identifier(posting_id, "posting identity")
            if posting_id in posting_ids:
                raise InvalidInput("duplicate exact posting identity")
            posting_ids.add(posting_id)
            scope = transaction.portfolio_id, transaction.currency
            if scopes.setdefault(posting.account_id, scope) != scope:
                raise ScopeMismatch("an account cannot span portfolios or currencies")
            if posting.lot and posting.lot.operation in {"OPEN", "NET"} and not posting.lot.lot_id:
                raise InvalidInput("replay requires resolved stable lot identities")
            if posting.lot and posting.lot.lot_id:
                owner = transaction.root_transaction_id, posting.posting_key
                if lot_owners.setdefault(posting.lot.lot_id, owner) != owner:
                    raise InvalidInput("lot identity belongs to another logical posting")


def opening_fee(lot: ProjectionLot, quantity: int) -> int:
    if lot.fee_basis == "ORIGINAL":
        return allocate(lot.original_fee_minor, quantity, abs(lot.original_quantity), lot.fee_rounding)
    return allocate(lot.fee_minor, quantity, abs(lot.quantity), lot.fee_rounding)


def replay(transactions: Sequence[ReplayTransaction]) -> AccountingProjection:
    """Compute once from complete effective facts; never process physical reversals.

    ORIGINAL fees retain original-quantity floor arithmetic. REMAINING fees
    exhaust the fee balance when the acquisition is fully consumed. Both are
    intentional policies, including their different final rounding residue.
    """
    transactions = tuple(transactions)
    validate_scope(transactions)
    lots, balances = {}, {}
    acquisitions, consumptions = [], []
    acquired_ids = set()
    for transaction in sorted(transactions, key=ordering):
        facts = transaction.facts
        for posting, posting_id in zip(facts.postings, transaction.posting_ids, strict=True):
            balances[posting.account_id] = integer(
                balances.get(posting.account_id, 0) + posting.amount_minor, "account balance",
            )
            if not posting.quantity_delta:
                continue
            policy = posting.lot
            sign = 1 if posting.quantity_delta > 0 else -1
            remaining = abs(posting.quantity_delta)
            amount, fee = posting.amount_minor, policy.fee_minor
            candidates = ([] if policy.operation == "OPEN" else [
                lot for lot in lots.values() if lot.account_id == posting.account_id
                and lot.instrument_code == posting.instrument_code and lot.quantity * sign < 0
            ])
            if policy.selections:
                by_id = {lot.lot_id: lot for lot in candidates}
                selections = []
                for selection in policy.selections:
                    lot = by_id.get(selection.lot_id)
                    if lot is None or selection.quantity > abs(lot.quantity):
                        raise InsufficientLots("explicit lot selection is unavailable or insufficient",
                                               transaction_id=transaction.transaction_id,
                                               posting_key=posting.posting_key, lot_id=selection.lot_id)
                    selections.append((lot, selection.quantity))
            else:
                selections = [(lot, abs(lot.quantity)) for lot in candidates]
            ordinal = 0
            for lot, limit in selections:
                if not remaining:
                    break
                matched = min(remaining, limit)
                open_amount = allocate(lot.amount_minor, matched, abs(lot.quantity), lot.rounding)
                open_fee = opening_fee(lot, matched)
                close_amount = allocate(amount, matched, remaining, policy.rounding)
                close_fee = allocate(fee, matched, remaining, policy.fee_rounding)
                consumptions.append(Consumption(
                    transaction.portfolio_id, transaction.root_transaction_id, transaction.transaction_id,
                    posting_id, posting.posting_key, ordinal, lot.root_transaction_id,
                    lot.opening_transaction_id, lot.opening_posting_id, lot.posting_key, lot.lot_id,
                    matched, open_amount, close_amount, open_fee, close_fee,
                ))
                ordinal += 1
                remaining -= matched
                amount -= close_amount
                fee -= close_fee
                if matched == abs(lot.quantity):
                    del lots[lot.lot_id]
                else:
                    lots[lot.lot_id] = replace(lot, quantity=lot.quantity + sign * matched,
                                             amount_minor=lot.amount_minor - open_amount,
                                             fee_minor=lot.fee_minor - open_fee)
            if remaining and policy.operation == "CLOSE":
                raise InsufficientLots("closing quantity exceeds available lots",
                                       transaction_id=transaction.transaction_id, posting_key=posting.posting_key,
                                       quantity=abs(posting.quantity_delta), unavailable_quantity=remaining)
            if remaining:
                if policy.lot_id in acquired_ids:
                    raise InvalidInput("duplicate acquisition lot identity")
                acquired_ids.add(policy.lot_id)
                lot = ProjectionLot(
                    policy.lot_id, transaction.portfolio_id, posting.account_id, posting.instrument_code,
                    transaction.root_transaction_id, transaction.transaction_id, posting_id, posting.posting_key,
                    facts.business_date, facts.occurred_at, facts.sequence, transaction.ordering_key,
                    sign * remaining, amount, fee, sign * remaining, amount, fee,
                    posting.price.scaled if posting.price else None, posting.price.scale if posting.price else None,
                    policy.rounding, policy.fee_rounding, policy.fee_basis, policy.cost_includes_fee,
                )
                lots[lot.lot_id] = lot
                acquisitions.append(lot)
    for lot in (*acquisitions, *lots.values()):
        integer(lot.cost_minor, "lot cost")
    for consumption in consumptions:
        integer(consumption.realized_pnl_minor, "realized P&L")
    return AccountingProjection(balances, tuple(acquisitions), tuple(lots.values()), tuple(consumptions))

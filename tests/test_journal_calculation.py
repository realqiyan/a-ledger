"""Economic parity with frozen pre-ORM facts, without any database replay code."""

from dataclasses import replace
import json
from pathlib import Path
import sqlite3

import pytest

from a_ledger.errors import InvalidInput, NumericRangeError
from a_ledger.journal import LotPolicy, LotSelection, PostingInput, Price, TransactionInput
from a_ledger.journal.calculation import InsufficientLots, replay
from a_ledger.domain.projection import ReplayTransaction


def transaction(key, quantity, amount, *, fee=0, rounding="FLOOR", basis="REMAINING",
                operation=None, day="2026-01-01", sequence=0, selections=(), lot_id=None):
    operation = operation or ("OPEN" if quantity > 0 else "CLOSE")
    policy = LotPolicy(operation, fee, rounding, rounding, basis, False, selections,
                       (lot_id or "lot:" + key) if operation != "CLOSE" else None)
    facts = TransactionInput("TRADE", day, f"{day}T10:00:00+08:00", (
        PostingInput("security", "stock", amount, "ETF", quantity, lot=policy),
        PostingInput("fee", "fee", fee), PostingInput("cash", "cash", -amount-fee),
    ), sequence)
    return ReplayTransaction("p", "CNY", key, "tx:" + key, key, facts,
                             tuple(f"posting:{key}:{index}" for index in range(3)))


@pytest.mark.parametrize("rounding,expected", [("FLOOR", 1), ("HALF_EVEN", 2)])
def test_integer_rounding_policy(rounding, expected):
    result = replay((transaction("buy", 2, 3, rounding=rounding),
                     transaction("sell", -1, -4, day="2026-01-02")))
    assert result.consumptions[0].open_amount_minor == expected


@pytest.mark.parametrize("basis,expected", [("ORIGINAL", [0, 0, 0]), ("REMAINING", [0, 1, 1])])
def test_fee_residue_policy_is_preserved(basis, expected):
    buys = (transaction("buy", 3, 9, fee=2, basis=basis),)
    sells = tuple(transaction(f"sell{index}", -1, -4, day="2026-01-02", sequence=index) for index in range(3))
    assert [item.open_fee_minor for item in replay(buys+sells).consumptions] == expected


def test_net_closes_opposite_side_and_opens_only_residual():
    result = replay((transaction("short", -10, -100, fee=3, operation="OPEN"),
                     transaction("long", 4, 50, sequence=1),
                     transaction("net", 15, 180, fee=5, operation="NET", day="2026-01-02")))
    assert [(lot.quantity, lot.amount_minor, lot.fee_minor) for lot in result.remaining_lots] == [(4, 50, 0), (5, 60, 2)]
    assert result.consumptions[0].close_amount_minor == 120
    assert result.consumptions[0].close_fee_minor == 3


def test_insufficient_explicit_lot_reports_exact_context():
    with pytest.raises(InsufficientLots) as exc:
        replay((transaction("buy", 2, 20), transaction("sell", -3, -40, day="2026-01-02",
                selections=(LotSelection("lot:buy", 3),))))
    assert exc.value.context["lot_id"] == "lot:buy"
    assert exc.value.context["transaction_id"] == "tx:sell"


@pytest.mark.parametrize("value", [True, 1.1])
def test_money_rejects_non_integer_values(value):
    with pytest.raises(InvalidInput):
        PostingInput("cash", "cash", value)


def test_numeric_range_is_explicit_and_never_coerced_to_float():
    with pytest.raises(NumericRangeError):
        Price(2**63, 1)
    with pytest.raises(NumericRangeError):
        replay((transaction("one", 1, 2**63-1), transaction("two", 1, 1)))


def test_equal_times_use_stable_ordering_key_and_preserve_posting_order():
    first = transaction("a", 1, 10)
    second = transaction("b", 1, 20)
    sell = transaction("close", -1, -30, day="2026-01-02")
    result = replay((second, first, sell))
    assert result.consumptions[0].opening_root_transaction_id == "a"
    assert result.consumptions[0].opening_posting_id == "posting:a:0"
    assert result.consumptions[0].realized_pnl_minor == 20


def test_input_and_projection_are_immutable_and_naive_aware_mix_rejected():
    original = transaction("buy", 2, 20)
    result = replay((original,))
    with pytest.raises(TypeError):
        result.account_balances["cash"] = 100
    naive = replace(transaction("later", 1, 5), facts=replace(
        original.facts, occurred_at="2026-01-02T10:00:00"))
    with pytest.raises(InvalidInput, match="cannot mix"):
        replay((original, naive))

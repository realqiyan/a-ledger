"""Ordinary reads reject stale projections; explicit maintenance preserves facts."""

from unittest.mock import patch

import pytest

from a_ledger.errors import CorruptHistory, ProjectionUnavailable
from a_ledger.facade import Ledger
from a_ledger.schema import rebuild_projection, validate
from journal_fixtures import batch, facts, post


def test_lot_reads_keep_exact_opening_and_closing_references(book):
    journal, _, connection = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    sell = journal.execute(batch("sell", post("sell", facts(-5, -750, day="2026-08-02")))).items[0].root_transaction_id
    queries = Ledger(connection).queries
    with patch("a_ledger.journal.service.replay", side_effect=AssertionError("read must not replay")):
        lots = queries.list_lots("p")
        assert lots.total == 1
        assert lots.items[0].quantity == 5
        assert lots.items[0].opening_transaction_id == original
        assert queries.positions("p")[0].net_quantity == 5
        consumptions = queries.consumptions("p", closing_transaction_ids=(sell,))
        assert consumptions.total == 1
        assert consumptions.items[0].opening_transaction_id == original
        assert consumptions.items[0].realized_pnl_minor == 250
        assert queries.get_lots("p", (lots.items[0].lot_id, "missing")).missing == ("missing",)


def test_stale_projection_does_not_hide_fact_balances_or_trigger_repair(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    connection.exec_driver_sql("UPDATE ledger_portfolios SET projection_token='stale'")
    queries = Ledger(connection).queries
    assert queries.account_balances("p")["stock"] == 1000
    with pytest.raises(ProjectionUnavailable):
        queries.list_lots("p")
    with pytest.raises(ProjectionUnavailable):
        queries.consumptions("p")
    rebuild_projection(connection, ("p",))
    assert queries.list_lots("p").items[0].quantity == 10
    validate(connection, depth="FULL")


def test_full_validation_detects_corruption_without_repairing_it(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    journal.execute(batch("sell", post("sell", facts(-5, -750, day="2026-08-02"))))
    validate(connection, depth="FULL")
    connection.exec_driver_sql("UPDATE ledger_consumptions SET open_amount_minor=499")
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(CorruptHistory, match="projections disagree"):
        validate(connection, depth="FULL")
    assert tuple(connection.connection.driver_connection.iterdump()) == before
    rebuild_projection(connection, ("p",))
    validate(connection, depth="FULL")


def test_fully_consumed_and_inactive_lot_identities_remain_resolvable(book):
    from a_ledger.journal import Reverse
    journal, _, connection = book
    buy = journal.execute(batch("buy", post())).items[0].root_transaction_id
    queries = Ledger(connection).queries
    lot_id = queries.list_lots("p").items[0].lot_id
    sell = journal.execute(batch("sell", post("sell", facts(-10, -1500, day="2026-08-02")))).items[0].root_transaction_id
    assert queries.get_lots("p", (lot_id,)).items[lot_id].status == "FULLY_CONSUMED"
    for target in (sell, buy):
        command = batch("reverse:"+target, Reverse("reverse", target, "canceled"))
        journal.execute(command, expected=journal.preview(command).guard)
    archived = queries.get_lots("p", (lot_id,)).items[lot_id]
    assert archived.status == "INACTIVE"
    assert archived.last_known_posting.transaction_id == buy


@pytest.mark.parametrize("column", ["remaining_amount_minor=777", "remaining_fee_minor=9"])
def test_fully_consumed_lot_cannot_retain_amount_or_fees(book, column):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    journal.execute(batch("sell", post("sell", facts(-10, -1500, day="2026-08-02"))))
    connection.exec_driver_sql(f"UPDATE ledger_lot_balances SET {column}")
    ledger = Ledger(connection)
    with pytest.raises(CorruptHistory):
        ledger.queries.list_lots("p", include_closed=True)
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")
    rebuild_projection(connection, ("p",))
    validate(connection, depth="FULL")
    lot = ledger.queries.list_lots("p", include_closed=True).items[0]
    assert (lot.quantity, lot.amount_minor, lot.fee_minor) == (0, 0, 0)

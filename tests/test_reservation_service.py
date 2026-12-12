"""Reservation state and execution settlement remain atomic with journal facts."""

from dataclasses import replace

import pytest

from a_ledger.errors import PreviewStale, ReservationConflict
from a_ledger.journal import CommandKey, Replace, SourceIdentity
from a_ledger.facade import Ledger
from journal_fixtures import batch, facts, post


def reserve_quantity(service, key="reserve", quantity=3):
    return service.reserve_quantity(portfolio_id="p", account_id="stock", instrument_code="ETF", quantity=quantity,
                                    source=SourceIdentity("order", key), command=CommandKey("order", key))


def test_create_then_release_still_invalidates_existing_preview(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    command = batch("next", post("next"))
    preview = journal.preview(command)
    reservations = Ledger(connection).reservations
    reservation = reserve_quantity(reservations)
    reservations.release(portfolio_id="p", reservation_id=reservation.reservation_id,
                         command=CommandKey("order", "release"), reason="canceled")
    with pytest.raises(PreviewStale):
        journal.execute(command, expected=preview.guard)


def test_real_fill_posts_before_consuming_reservation(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    reservations = Ledger(connection).reservations
    reservation = reserve_quantity(reservations, quantity=8)
    journal.execute(batch("sell", post("sell", facts(-8, -1200, day="2026-08-02"))))
    with pytest.raises(ReservationConflict):
        reservations.validate("p")
    result = reservations.consume(portfolio_id="p", reservation_id=reservation.reservation_id,
                                  command=CommandKey("order", "consume"), consumed_quantity=8)
    assert result.status == "CONSUMED"
    reservations.validate("p")


def test_historical_correction_checks_outstanding_reservation(book):
    journal, _, connection = book
    root = journal.execute(batch("buy", post())).items[0].root_transaction_id
    reservations = Ledger(connection).reservations
    reserve_quantity(reservations, quantity=8)
    correction = batch("correct", Replace("replace", root, facts(5, 500), "quantity changed"))
    with pytest.raises(ReservationConflict):
        journal.preview(correction)


def test_completed_consumption_retry_does_not_change_preview_state(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    reservations = Ledger(connection).reservations
    reservation = reserve_quantity(reservations, quantity=2)
    command = CommandKey("order", "consume")
    first = reservations.consume(portfolio_id="p", reservation_id=reservation.reservation_id,
                                 command=command, consumed_quantity=3)
    pending = batch("next", post("next"))
    preview = journal.preview(pending)
    assert reservations.consume(portfolio_id="p", reservation_id=reservation.reservation_id,
                                command=command, consumed_quantity=3) == first
    assert journal.execute(pending, expected=preview.guard).items[0].status == "CREATED"


def test_failed_outer_command_rolls_back_order_journal_reservation_and_receipt(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    reservations = Ledger(connection).reservations
    reservation = reserve_quantity(reservations, quantity=3)
    connection.exec_driver_sql("CREATE TABLE test_orders (id TEXT PRIMARY KEY, status TEXT)")
    connection.exec_driver_sql("INSERT INTO test_orders VALUES ('order', 'PENDING')")
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(RuntimeError):
        with connection.begin_nested():
            connection.exec_driver_sql("UPDATE test_orders SET status='FILLED'")
            journal.execute(batch("fill", post("fill", facts(-3, -450, day="2026-08-02"))))
            reservations.consume(portfolio_id="p", reservation_id=reservation.reservation_id,
                                  command=CommandKey("order", "consume"), consumed_quantity=3)
            raise RuntimeError("business binding failed")
    assert tuple(connection.connection.driver_connection.iterdump()) == before
    assert journal.get_command_result("p", CommandKey("test", "fill")) is None


def test_cash_supplemental_coverage_uses_maximum_not_sum(book):
    journal, _, connection = book
    root = journal.execute(batch("buy", post())).items[0].root_transaction_id
    reservations = Ledger(connection).reservations
    for key in ("one", "two"):
        reservations.reserve_amount(portfolio_id="p", account_id="cash", amount_minor=50,
            source=SourceIdentity("order", key), command=CommandKey("order", key),
            supplemental_availability_minor=1100)
    reservations.validate("p")
    command = batch("correct", Replace("replace", root, facts(amount=1050), "cost changed"))
    with pytest.raises(ReservationConflict):
        journal.preview(command)


def test_v1_journal_and_reservation_receipts_replay_utf8_requests_after_release(book):
    from hashlib import sha256

    journal, _, connection = book
    reservations = Ledger(connection).reservations
    buy = batch("买入", post("成交"))
    preview = journal.preview(buy)
    journal.execute(buy, expected=preview.guard)
    reservation = reserve_quantity(reservations, key="预留")
    release = dict(portfolio_id="p", reservation_id=reservation.reservation_id,
                   command=CommandKey("order", "释放"), reason="撤销")
    released = reservations.release(**release)
    before = tuple(connection.connection.driver_connection.iterdump())
    assert journal.execute(buy, expected=preview.guard).replayed
    assert reserve_quantity(reservations, key="预留") == reservation
    assert reservations.release(**release) == released
    assert tuple(connection.connection.driver_connection.iterdump()) == before

    rows = connection.exec_driver_sql(
        "SELECT command_key, request_json, request_digest FROM ledger_command_receipts"
    ).all()
    assert len(rows) == 3
    digests = {}
    for key, text, digest in rows:
        assert key in text
        assert sha256(text.encode("utf-8")).hexdigest() == digest
        digests[key] = digest
    # Observed with SDK 0.3.0. Release references a generated reservation ID.
    assert digests["买入"] == preview.input_digest == (
        "945a20bba23e4d38300182f161efd9e62a6b8e4619c5b31a3239ffbe8241d1e6"
    )

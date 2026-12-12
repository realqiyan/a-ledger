"""Damaged copies must not return another command's result or conceal stale projections."""
import pytest

from a_ledger import Ledger
from a_ledger.errors import CorruptHistory
from a_ledger.journal import CommandKey, SourceIdentity
from a_ledger.schema import validate
from journal_fixtures import batch, facts, post


def _damage_copy(connection, table, changes):
    # Simulate a damaged file with intact trigger DDL. Never relax production writes.
    trigger = f"ledger_{table}_update_immutable"
    ddl = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name=?", (trigger,)).scalar_one()
    connection.exec_driver_sql(f"DROP TRIGGER {trigger}")
    connection.exec_driver_sql(f"UPDATE ledger_{table} SET {changes}")
    connection.exec_driver_sql(ddl)


def test_swapped_journal_result_rejected_by_lookup_retry_and_full_validation(book):
    journal, _, connection = book
    first = batch("first", post("one"))
    journal.execute(first)
    journal.execute(batch("second", post("two")))
    _damage_copy(connection, "command_receipts",
                 "result_json=(SELECT result_json FROM ledger_command_receipts WHERE command_key='second') "
                 "WHERE command_key='first'")
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(CorruptHistory):
        journal.get_command_result("p", first.command)
    with pytest.raises(CorruptHistory):
        journal.execute(first)
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")
    assert tuple(connection.connection.driver_connection.iterdump()) == before


def test_swapped_reservation_result_cannot_change_order_source(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    reservations = Ledger(connection).reservations

    def reserve(name):
        return reservations.reserve_quantity(
            portfolio_id="p", account_id="stock", instrument_code="ETF", quantity=2,
            source=SourceIdentity("order", name), command=CommandKey("reserve", name),
        )

    reserve("one")
    reserve("two")
    _damage_copy(connection, "command_receipts",
                 "result_json=(SELECT result_json FROM ledger_command_receipts WHERE command_key='two') "
                 "WHERE command_key='one'")
    with pytest.raises(CorruptHistory):
        reserve("one")
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")


@pytest.mark.parametrize("column", ["request_digest='altered'", "request_json='{}'", "digest_version=2"])
def test_invalid_request_evidence_refused_without_repair(book, column):
    journal, _, connection = book
    command = batch("buy", post())
    journal.execute(command)
    _damage_copy(connection, "command_receipts", column)
    with pytest.raises(CorruptHistory):
        journal.get_command_result("p", command.command)
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")


@pytest.mark.parametrize("tamper", ["payload_json='{}'", "payload_digest='changed'"])
def test_changed_audit_evidence_rejected_by_query_and_restore(book, tamper):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    _damage_copy(connection, "audit_events", tamper)
    with pytest.raises(CorruptHistory):
        Ledger(connection).queries.list_audit("p")
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")

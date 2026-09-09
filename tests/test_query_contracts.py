"""Business adapters compose detached references and reservation availability."""

import pytest

from a_ledger.journal import CommandKey, SourceIdentity
from a_ledger.queries.contracts import AvailabilityRequest, LedgerReference
from a_ledger.facade import Ledger
from journal_fixtures import batch, post


def test_reference_validation_checks_scope_and_exact_relationships_in_batches(book):
    journal, accounts, connection = book
    accounts.create_portfolio("other", code="other", currency="CNY")
    result = journal.execute(batch("buy", post())).items[0]
    root = result.root_transaction_id
    posting_id = result.created_transactions[0].postings[0].posting_id
    references = (
        LedgerReference("ROOT", root, "p"),
        LedgerReference("POSTING", posting_id, "p", root_transaction_id=root, transaction_id=root, account_id="stock"),
        LedgerReference("POSTING", posting_id, "other"),
        LedgerReference("POSTING", posting_id, "p", account_id="cash"),
        LedgerReference("ROOT", "missing", "p"),
    )
    checked = Ledger(connection).queries.validate_references(references)
    assert [item.valid for item in checked] == [True, True, False, False, False]
    assert [item.problem for item in checked[2:]] == ["scope_mismatch", "relationship_mismatch", "not_found"]


def test_reservation_batch_queries_and_availability_are_explicit(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    source = SourceIdentity("order", "one")
    reservation = Ledger(connection).reservations.reserve_quantity(
        portfolio_id="p", account_id="stock", instrument_code="ETF", quantity=3,
        source=source, command=CommandKey("order", "reserve"),
    )
    queries = Ledger(connection).queries
    assert queries.list_reservations("p", statuses=("ACTIVE",)).total == 1
    assert queries.get_reservations("p", (reservation.reservation_id, "missing")).missing == ("missing",)
    assert queries.find_reservation_sources("p", (source,)).items[source].reservation_id == reservation.reservation_id
    request = AvailabilityRequest("stock", "ETF")
    available = queries.availability("p", (request,)).items[request]
    assert (available.net_quantity, available.positive_open_quantity, available.reserved_quantity, available.available_quantity) == (10, 10, 3, 7)


def test_audit_results_are_detached_and_nested_values_are_immutable(book):
    journal, _, connection = book
    journal.execute(batch("buy", post()))
    events = Ledger(connection).queries.list_audit("p", command=CommandKey("test", "buy"))
    assert events.total == 1
    event = events.items[0]
    assert event.details["kind"] == "POSTED"
    with pytest.raises(TypeError):
        event.details["kind"] = "changed"

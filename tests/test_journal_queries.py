"""Ledger pagination, exact history and aggregates do not recompute FIFO."""

from unittest.mock import patch

import pytest
from sqlalchemy import event

from a_ledger.journal import Replace, Reverse, SourceIdentity
from a_ledger.facade import Ledger
from journal_fixtures import batch, facts, post


def test_paged_account_filter_keeps_complete_balanced_postings(book):
    journal, _, connection = book
    journal.execute(batch("batch", *(post(f"buy{index}", facts(amount=1000+index)) for index in range(4))))
    queries = Ledger(connection).queries
    with patch("a_ledger.journal.service.replay", side_effect=AssertionError("ordinary read must not replay")):
        page = queries.list_journal("p", account_ids=("stock",), limit=2, offset=1)
        assert page.total == 4
        assert len(page.items) == 2
        assert all(len(row.transaction.postings) == 3 for row in page.items)
        assert all(sum(posting.amount_minor for posting in row.transaction.postings) == 0 for row in page.items)
        assert queries.account_balances("p")["stock"] == 4006


def test_canceled_root_is_distinct_from_missing_and_keeps_source(book):
    journal, _, connection = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    reverse = batch("reverse", Reverse("reverse", original, "cancel"))
    journal.execute(reverse, expected=journal.preview(reverse).guard)
    queries = Ledger(connection).queries
    assert queries.list_journal("p").total == 0
    page = queries.list_journal("p", include_reversed=True)
    assert page.total == 1
    assert page.items[0].status == "REVERSED"
    assert page.items[0].transaction.transaction_id == original
    current = queries.get_current_transactions("p", (original, "missing"))
    assert current.items[original].status == "REVERSED"
    assert current.items[original].transaction is None
    assert current.missing == ("missing",)
    assert queries.has_history("p")
    assert queries.find_sources("p", (SourceIdentity("broker", "buy"),)).items[SourceIdentity("broker", "buy")].transaction_id == original


def test_correction_history_and_as_of_balance_use_effective_economic_date(book):
    journal, _, connection = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    command = batch("correct", Replace("replace", original, facts(amount=1200, day="2026-08-03"), "time changed"))
    journal.execute(command, expected=journal.preview(command).guard)
    queries = Ledger(connection).queries
    history = queries.list_history("p", original)
    assert [row.kind for row in history.items] == ["POSTED", "REVERSAL", "POSTED"]
    assert queries.get_transaction("p", original).postings[0].amount_minor == 1000
    assert queries.account_balances("p", as_of="2026-08-02")["stock"] == 0
    assert queries.account_balances("p", as_of="2026-08-03")["stock"] == 1200
    assert queries.account_balances("p")["stock"] == 1200


def test_business_candidate_intersection_happens_before_count_and_pagination(book):
    journal, _, connection = book
    roots = []
    for index in range(5):
        result = journal.execute(batch(str(index), post(str(index), facts(day=f"2026-08-0{index+1}"))))
        roots.append(result.items[0].root_transaction_id)
    queries = Ledger(connection).queries
    candidates = (roots[0], roots[3], roots[4], *(f"missing:{index}" for index in range(10000)))
    page = queries.list_journal("p", root_transaction_ids=candidates, limit=1, offset=1)
    assert page.total == 3
    assert page.items[0].root_transaction_id == roots[3]
    assert queries.list_journal("p", root_transaction_ids=()).total == 0
    assert queries.get_transactions("p", ()).items == {}
    assert queries.account_balances("p", account_ids=()) == {}


def test_page_query_statement_count_is_independent_of_page_size(book):
    journal, _, connection = book
    journal.execute(batch("many", *(post(str(index)) for index in range(50))))
    queries = Ledger(connection).queries
    calls = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        calls.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        queries.list_journal("p", limit=1)
        small = len(calls)
        calls.clear()
        queries.list_journal("p", limit=50)
        assert len(calls) == small == 4
    finally:
        event.remove(connection, "before_cursor_execute", record)


def test_sequence_watermark_includes_reversed_history_and_is_scoped(book):
    from dataclasses import replace

    journal, _, connection = book
    queries = Ledger(connection).queries
    assert queries.max_sequence('p') == 0
    result = journal.execute(batch('ordered', post('ordered', replace(facts(), sequence=73))))
    root = result.items[0].root_transaction_id
    command = batch('cancel-ordered', Reverse('cancel', root, 'cancel'))
    journal.execute(command, expected=journal.preview(command).guard)
    with patch('a_ledger.journal.service.replay', side_effect=AssertionError('read must not replay')):
        assert queries.max_sequence('p') == 73
        assert queries.max_sequence('other') == 0

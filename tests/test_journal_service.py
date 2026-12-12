"""Historical commands and previews through public capability interfaces."""

from dataclasses import replace

import pytest
from sqlalchemy import insert

from a_ledger.errors import IdempotencyConflict, InvalidInput, PreviewStale, SchemaMismatch, SourceConflict, TargetChanged
from a_ledger.journal import CommandKey, JournalBatch, LotPolicy, Post, PostingInput, Replace, Reverse, SourceIdentity, TransactionInput
from a_ledger.schema import install, renew_store_epoch
from a_ledger.sqlite import create_sqlite_engine, write_transaction


from journal_fixtures import batch, facts, post


@pytest.mark.parametrize("damage", ["schema_version=999", "engine_version='unknown'"])
def test_preview_and_new_commands_reject_unsupported_store_before_posting(book, damage):
    journal, _, connection = book
    command = batch("one", post())
    connection.exec_driver_sql(f"UPDATE ledger_store_state SET {damage}")
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(SchemaMismatch):
        journal.preview(command)
    with pytest.raises(SchemaMismatch):
        journal.execute(command)
    assert tuple(connection.connection.driver_connection.iterdump()) == before


def test_preview_does_not_write_and_committed_result_has_same_lot_identity(book):
    journal, _, connection = book
    command = batch("one", post())
    before = tuple(connection.connection.driver_connection.iterdump())
    preview = journal.preview(command)
    assert tuple(connection.connection.driver_connection.iterdump()) == before
    result = journal.execute(command, expected=preview.guard)
    assert result.items[0].original_transaction_id == result.items[0].root_transaction_id
    next_preview = journal.preview(batch("next", post("sell", facts(-5, -750, day="2026-08-02"))))
    assert next_preview.before.remaining_lots[0].lot_id == preview.after.remaining_lots[0].lot_id
    assert next_preview.before.account_balances == preview.after.account_balances
    assert next_preview.after.consumptions[0].realized_pnl_minor == 250


def test_correction_replays_downstream_and_preserves_original_source(book):
    journal, _, _ = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    journal.execute(batch("sell", post("sell", facts(-5, -750, day="2026-08-02"))))
    command = batch("correct", Replace("replace", original, facts(amount=1200), "correct cost"))
    preview = journal.preview(command)
    assert preview.before.consumptions[0].realized_pnl_minor == 250
    assert preview.after.consumptions[0].realized_pnl_minor == 150
    assert preview.after.remaining_lots[0].amount_minor == 600
    result = journal.execute(command, expected=preview.guard)
    assert [item.kind for item in result.items[0].created_transactions] == ["REVERSAL", "POSTED"]
    assert result.items[0].root_transaction_id == original
    repeat_source = journal.execute(batch("same-source", post())).items[0]
    assert repeat_source.status == "SOURCE_ALREADY_RECORDED"
    assert repeat_source.original_transaction_id == original


def test_receipt_retry_precedes_stale_guard_and_changed_target(book):
    journal, _, _ = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    command = batch("correct", Replace("replace", original, facts(amount=1200), "correction"))
    preview = journal.preview(command)
    result = journal.execute(command, expected=preview.guard)
    replayed = journal.execute(command, expected=preview.guard)
    assert replayed.replayed
    assert replayed.items == result.items
    assert journal.get_command_result("p", command.command).items == result.items
    changed = batch("correct", Replace("replace", original, facts(amount=1300), "correction"))
    with pytest.raises(IdempotencyConflict):
        journal.execute(changed, expected=preview.guard)


def test_reverse_keeps_source_reserved_and_has_no_effective_lots(book):
    journal, _, _ = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    command = batch("reverse", Reverse("reverse", original, "canceled"))
    preview = journal.preview(command)
    assert preview.after.remaining_lots == ()
    journal.execute(command, expected=preview.guard)
    assert journal.execute(batch("repeat", post())).items[0].original_transaction_id == original
    with pytest.raises(SourceConflict):
        journal.execute(batch("changed", post(value=facts(amount=1300))))
    with pytest.raises(TargetChanged):
        journal.preview(batch("again", Reverse("reverse", original, "again")))


def test_fresh_preview_required_after_account_or_store_state_changes(book):
    journal, accounts, connection = book
    command = batch("buy", post())
    preview = journal.preview(command)
    accounts.create_account("new", portfolio_id="p", code="new", category="ASSET")
    with pytest.raises(PreviewStale):
        journal.execute(command, expected=preview.guard)
    fresh = journal.preview(command)
    renew_store_epoch(connection)
    with pytest.raises(PreviewStale):
        journal.execute(command, expected=fresh.guard)


def test_duplicate_sources_in_batch_are_rejected_without_writes(book):
    journal, _, connection = book
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(InvalidInput):
        journal.execute(batch("duplicates", post(), replace(post(), item_key="second")))
    assert tuple(connection.connection.driver_connection.iterdump()) == before


def test_correction_without_preview_is_rejected(book):
    journal, _, _ = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    with pytest.raises(PreviewStale):
        journal.execute(batch("reverse", Reverse("reverse", original, "reason")))


def test_source_retry_reuses_original_pinned_lot_identity(book):
    journal, _, _ = book
    original_facts = facts()
    security = original_facts.postings[0]
    pinned = replace(original_facts, postings=(replace(security, lot=replace(security.lot, lot_id="legacy-stable-lot")),
                                             *original_facts.postings[1:]))
    original = journal.execute(batch("pinned", post(value=pinned))).items[0]
    retried = journal.execute(batch("retry", post(value=original_facts))).items[0]
    assert retried.status == "SOURCE_ALREADY_RECORDED"
    assert retried.original_transaction_id == original.original_transaction_id


def test_archived_portfolio_allows_correction_but_rejects_new_fact(book):
    journal, accounts, _ = book
    original = journal.execute(batch("buy", post())).items[0].root_transaction_id
    accounts.archive_portfolio("p")
    with pytest.raises(InvalidInput, match="archived"):
        journal.execute(batch("new", post("new")))
    command = batch("reverse", Reverse("reverse", original, "reason"))
    journal.execute(command, expected=journal.preview(command).guard)
    with pytest.raises(InvalidInput, match="history"):
        accounts.delete_empty_portfolio("p")

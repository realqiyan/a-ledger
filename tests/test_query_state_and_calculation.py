"""Consumer preview markers and detached calculations share accounting rules."""
from unittest.mock import patch
from dataclasses import replace
from a_ledger.schema import renew_store_epoch

from a_ledger.calculation import ReplayTransaction, calculate_projection
from a_ledger.facade import Ledger
from a_ledger.journal import Replace, Reverse
from journal_fixtures import batch, facts, post


def test_state_marker_tracks_corrections_and_restore_without_read_replay(book):
    journal, _, connection = book
    sdk = Ledger(connection)
    empty = sdk.queries.state_token('p')
    original = journal.execute(batch('buy', post())).items[0].root_transaction_id
    posted = sdk.queries.state_token('p')
    assert empty != posted
    with patch('a_ledger.journal.service.replay', side_effect=AssertionError('read replay')):
        assert sdk.queries.state_token('p') == posted
    command = batch('correct', Replace('replace', original, facts(amount=1200), 'cost'))
    journal.execute(command, expected=journal.preview(command).guard)
    assert sdk.queries.state_token('p') != posted
    corrected = sdk.queries.state_token('p')
    renew_store_epoch(connection)
    assert sdk.queries.state_token('p') != corrected


def test_activity_counts_effective_postings_and_retained_history(book):
    journal, _, connection = book
    original = journal.execute(batch('buy', post())).items[0].root_transaction_id
    sdk = Ledger(connection)
    assert {x.account_id:x.posting_count for x in sdk.queries.account_activity('p')} == {
        'cash':1, 'stock':1, 'fee':1,
    }
    reverse = batch('reverse', Reverse('cancel', original, 'cancel'))
    journal.execute(reverse, expected=journal.preview(reverse).guard)
    assert all(x.posting_count == 0 for x in sdk.queries.account_activity('p'))
    assert all(x.posting_count == 2 for x in sdk.queries.account_activity('p', current_only=False))


def test_detached_simulation_matches_committed_integer_costs(book):
    journal, _, connection = book
    inputs = (facts(quantity=3, amount=100, fee=5), facts(quantity=-1, amount=-50, fee=2, day='2026-08-02'))
    inputs = (replace(inputs[0], postings=(replace(inputs[0].postings[0], lot=replace(inputs[0].postings[0].lot, lot_id='lot')), *inputs[0].postings[1:])), inputs[1])
    detached = tuple(ReplayTransaction('p', 'CNY', str(i), str(i), str(i), value,
                                      tuple(f'{i}:{p.posting_key}' for p in value.postings))
                     for i,value in enumerate(inputs))
    projected = calculate_projection(detached)
    journal.execute(batch('trade', *(post(str(i), value) for i,value in enumerate(inputs))))
    sdk = Ledger(connection)
    actual = sdk.queries.list_lots('p').items
    assert [(x.quantity,x.amount_minor,x.fee_minor) for x in actual] == [
        (x.quantity,x.amount_minor,x.fee_minor) for x in projected.remaining_lots]
    assert sdk.queries.consumption_totals('p').realized_pnl_minor == sum(x.realized_pnl_minor for x in projected.consumptions)


def test_reservation_change_invalidates_consumer_marker(book):
    from a_ledger.journal import CommandKey, SourceIdentity
    journal, _, connection = book
    journal.execute(batch('buy', post()))
    sdk = Ledger(connection)
    before = sdk.queries.state_token('p')
    sdk.reservations.reserve_quantity(
        portfolio_id='p', account_id='stock', instrument_code='ETF', quantity=1,
        source=SourceIdentity('order', 'reserve'), command=CommandKey('order', 'reserve'),
    )
    assert sdk.queries.state_token('p') != before

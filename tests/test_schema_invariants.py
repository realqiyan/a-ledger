"""Direct persistence misuse must fail even when a service validation is bypassed."""

import json

import pytest
from sqlalchemy import insert, update
from sqlalchemy.exc import IntegrityError

from a_ledger.errors import CorruptHistory
from a_ledger.facade import Ledger
from a_ledger.schema import install, rebuild_projection, validate
from a_ledger.serialization import digest
from a_ledger.sqlite import create_sqlite_engine, write_transaction
from a_ledger.storage.sqlite.core_models import AccountRow, PortfolioRow, PostingRow, TransactionRow
from a_ledger.storage.sqlite.control_models import AuditRow, ReceiptRow, ReservationRow


@pytest.fixture
def connection():
    engine = create_sqlite_engine()
    with engine.connect() as connection:
        with write_transaction(connection):
            install(connection)
            for portfolio in ("p", "other"):
                connection.execute(insert(PortfolioRow), dict(
                    portfolio_id=portfolio, code=portfolio, currency="CNY", minor_unit=2,
                    status="ACTIVE", created_at="2026-01-01", journal_token="initial",
                    state_token="initial", projection_token="initial",
                ))
                for account in ("cash", "stock"):
                    connection.execute(insert(AccountRow), dict(
                        account_id=f"{portfolio}:{account}", portfolio_id=portfolio,
                        code=account, category="ASSET", created_at="2026-01-01",
                    ))
            yield connection
    engine.dispose()


def transaction(identity="t1", *, order=1, root="t1", reverses=None, replaces=None, **overrides):
    return dict(
        transaction_id=identity, portfolio_id="p", root_transaction_id=root,
        kind="REVERSAL" if reverses else "POSTED", reverses_transaction_id=reverses,
        replaces_transaction_id=replaces, event_code="TRADE", business_date="2026-01-01",
        occurred_at="2026-01-01T10:00:00+08:00", occurred_order="2026-01-01T02:00:00.000000",
        sequence=0, ordering_key="source-order", source_namespace="source" if identity == root else None,
        source_key="one" if identity == root else None, input_digest="digest" if identity == root else None,
        recorded_at="2026-01-01", record_order=order,
    ) | overrides


def posting(identity="p1", *, transaction_id="t1", **overrides):
    return dict(
        posting_id=identity, portfolio_id="p", transaction_id=transaction_id,
        account_id="p:cash", posting_key="cash", ordinal=0, amount_minor=100,
        quantity_delta=0, created_at="2026-01-01",
    ) | overrides


def test_root_reversal_replacement_chain_preserves_physical_history(connection):
    connection.execute(insert(TransactionRow), transaction())
    connection.execute(insert(PostingRow), posting())
    connection.execute(insert(PostingRow), posting("p2", account_id="p:stock", posting_key="stock", ordinal=1, amount_minor=-100))
    connection.execute(insert(TransactionRow), transaction("t2", order=2, reverses="t1"))
    connection.execute(insert(PostingRow), posting("p3", transaction_id="t2", reverses_posting_id="p1", amount_minor=-100))
    connection.execute(insert(PostingRow), posting("p4", transaction_id="t2", reverses_posting_id="p2",
                       account_id="p:stock", posting_key="stock", ordinal=1, amount_minor=100))
    connection.execute(insert(TransactionRow), transaction("t3", order=3, replaces="t1"))
    connection.execute(insert(PostingRow), posting("p5", transaction_id="t3", amount_minor=90))
    connection.execute(insert(PostingRow), posting("p6", transaction_id="t3", account_id="p:stock",
                       posting_key="stock", ordinal=1, amount_minor=-90))
    assert connection.exec_driver_sql(
        "SELECT sum(amount_minor) FROM ledger_postings WHERE account_id='p:cash'"
    ).scalar_one() == 90
    assert connection.exec_driver_sql("SELECT count(*) FROM ledger_postings").scalar_one() == 6
    assert connection.exec_driver_sql(
        "SELECT t.transaction_id FROM ledger_journal_transactions t WHERE kind='POSTED' "
        "AND NOT EXISTS (SELECT 1 FROM ledger_journal_transactions r WHERE r.reverses_transaction_id=t.transaction_id)"
    ).scalars().all() == ["t3"]


@pytest.mark.parametrize("changes", [
    {"account_id": "other:cash"},
    {"amount_minor": 1.5},
    {"amount_minor": -(2**63)},
    {"quantity_delta": 1},
    {"ordinal": -1},
    {"posting_key": ""},
    {"price_scaled": 1},
    {"price_scaled": -1, "price_scale": 1},
    {"lot_operation": "OPEN"},
    {"reverses_posting_id": "missing"},
])
def test_invalid_posting_is_rejected_by_storage(connection, changes):
    connection.execute(insert(TransactionRow), transaction())
    with pytest.raises(IntegrityError):
        with connection.begin_nested():
            connection.execute(insert(PostingRow), posting(**changes))
    assert connection.exec_driver_sql("SELECT count(*) FROM ledger_postings").scalar_one() == 0


@pytest.mark.parametrize("changes", [
    {"portfolio_id": "other"},
    {"ordering_key": "changed-order"},
    {"root_transaction_id": "missing"},
    {"reverses_transaction_id": "missing"},
    {"kind": "POSTED"},
    {"source_namespace": "extra-source", "source_key": "extra", "input_digest": "extra"},
])
def test_invalid_correction_scope_or_kind_is_rejected(connection, changes):
    connection.execute(insert(TransactionRow), transaction())
    with pytest.raises(IntegrityError):
        with connection.begin_nested():
            connection.execute(insert(TransactionRow), transaction("t2", order=2, reverses="t1") | changes)


def test_replacement_requires_exact_target_reversal(connection):
    connection.execute(insert(TransactionRow), transaction())
    with pytest.raises(IntegrityError, match="preceding reversal"):
        with connection.begin_nested():
            connection.execute(insert(TransactionRow), transaction("t2", order=2, replaces="t1"))


def test_reversal_posting_requires_exact_negation(connection):
    connection.execute(insert(TransactionRow), transaction())
    connection.execute(insert(PostingRow), posting())
    connection.execute(insert(TransactionRow), transaction("t2", order=2, reverses="t1"))
    with pytest.raises(IntegrityError, match="exactly negate"):
        with connection.begin_nested():
            connection.execute(insert(PostingRow), posting("p2", transaction_id="t2",
                               reverses_posting_id="p1", amount_minor=-99))


@pytest.mark.parametrize("model,field", [(TransactionRow, "event_code"), (PostingRow, "posting_key")])
def test_orm_style_updates_cannot_rewrite_facts(connection, model, field):
    connection.execute(insert(TransactionRow), transaction())
    connection.execute(insert(PostingRow), posting())
    with pytest.raises(IntegrityError, match="immutable"):
        with connection.begin_nested():
            connection.execute(update(model).values(**{field: "changed"}))


def test_reservation_original_and_terminal_state_are_immutable(connection):
    connection.execute(insert(ReservationRow), dict(
        reservation_id="r1", portfolio_id="p", account_id="p:cash", kind="AMOUNT", status="ACTIVE",
        source_namespace="source", source_key="reservation", input_digest="digest", amount_minor=100,
        supplemental_availability_minor=0, created_at="original", updated_at="original",
    ))
    with pytest.raises(IntegrityError, match="immutable"):
        with connection.begin_nested():
            connection.execute(update(ReservationRow).values(status="CONSUMED", consumed_amount_minor=120, amount_minor=120))
    connection.execute(update(ReservationRow).values(status="CONSUMED", consumed_amount_minor=120, updated_at="settled"))
    with pytest.raises(IntegrityError, match="immutable"):
        with connection.begin_nested():
            connection.execute(update(ReservationRow).values(status="ACTIVE", consumed_amount_minor=None))


def test_legacy_receipt_reserves_key_and_requires_imported_audit(connection):
    connection.execute(insert(AuditRow), dict(
        audit_id="archive", portfolio_id="p", action="LEGACY_RECORD_IMPORTED", entity_kind="OLD_COMMAND",
        entity_id="old-key", command_namespace="schema.migration", command_key="migration-one", reason="import",
        payload_version=1, payload_json="{}", payload_digest="digest", recorded_at="2026-01-01",
    ))
    receipt = dict(
        portfolio_id="p", command_namespace="business", command_key="old-key", status="LEGACY_ONLY",
        capability="journal", digest_version=1, request_digest="old-digest", legacy_audit_id="archive",
        recorded_at="2026-01-01",
    )
    connection.execute(insert(ReceiptRow), receipt)
    with pytest.raises(IntegrityError):
        with connection.begin_nested():
            connection.execute(insert(ReceiptRow), receipt)
    with pytest.raises(IntegrityError, match="immutable"):
        with connection.begin_nested():
            connection.execute(update(ReceiptRow).values(request_digest="replace-old-command"))


def _import_reversed_pair(connection, reason):
    missing = dict(occurred_at=None, occurred_order=None, sequence=None, history_note=reason, input_digest=None)
    connection.execute(insert(TransactionRow), transaction(
        **missing, legacy_source_namespace="archive", legacy_source_key="original",
    ))
    connection.execute(insert(TransactionRow), transaction("t2", order=2, reverses="t1", **missing))
    for index, (name, amount) in enumerate((("cash", 100), ("stock", -100))):
        values = dict(account_id="p:" + name, posting_key=name, ordinal=index)
        connection.execute(insert(PostingRow), posting(name, amount_minor=amount, **values))
        connection.execute(insert(PostingRow), posting(
            "reverse:" + name, transaction_id="t2", reverses_posting_id=name, amount_minor=-amount, **values,
        ))


def _migration_evidence(connection, manifest, *, valid_digest=True):
    payload = {"format": 1, "manifest": manifest}
    connection.execute(insert(AuditRow), dict(
        audit_id="migration", portfolio_id="p", action="SDK_MIGRATED", entity_kind="STORE",
        entity_id="source", reason="archived", recorded_at="2026-01-01", payload_version=1,
        payload_json=json.dumps(payload, indent=2), payload_digest=digest(payload) if valid_digest else "changed",
    ))


def test_exact_retention_survives_audit_reads_and_rebuild(connection):
    reason = "缺少原始时间"
    _import_reversed_pair(connection, reason)
    _migration_evidence(connection, {"retained_history_gaps": [{"transaction_id": "t1", "reason": reason}]})
    validate(connection, depth="FULL")
    queries = Ledger(connection).queries
    audit = queries.list_audit("p").items[0]
    assert audit.details["manifest"]["retained_history_gaps"][0]["reason"] == reason
    assert {row.history_note for row in queries.list_history("p", "t1").items} == {reason}
    rebuild_projection(connection, ("p",))
    validate(connection, depth="FULL")
    assert queries.list_audit("p").items == (audit,)


@pytest.mark.parametrize("manifest", [
    {"retained_history_gaps": [{"transaction_id": "gone", "reason": "missing"}]},
    {"retained_history_gaps": [{"transaction_id": "gone"}]},
    {"retained_history_gaps": None},
    {"retained_history_gaps": "wrong shape"},
    [],
])
def test_retention_approvals_cannot_outlive_all_annotated_records(connection, manifest):
    _migration_evidence(connection, manifest)
    before = tuple(connection.connection.driver_connection.iterdump())
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")
    with pytest.raises(CorruptHistory):
        rebuild_projection(connection, ("p",))
    assert tuple(connection.connection.driver_connection.iterdump()) == before


@pytest.mark.parametrize("entries", [
    [],
    [{"transaction_id": "t2", "reason": "approved"}],
    [{"transaction_id": "t1", "reason": "different"}],
    [{"transaction_id": "t1", "reason": "approved"}] * 2,
    [{"transaction_id": "t1"}],
    [{"transaction_id": [], "reason": "approved"}],
])
def test_retention_cannot_expand_or_change_an_approval(connection, entries):
    _import_reversed_pair(connection, "approved")
    _migration_evidence(connection, {"retained_history_gaps": entries})
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")


def test_invalid_migration_digest_is_rejected_even_with_no_retained_gaps(connection):
    _migration_evidence(connection, {}, valid_digest=False)
    with pytest.raises(CorruptHistory):
        validate(connection, depth="FULL")
    with pytest.raises(CorruptHistory):
        Ledger(connection).queries.list_audit("p")


def test_migration_without_retained_gaps_needs_no_history_notes(connection):
    _migration_evidence(connection, {})
    validate(connection, depth="FULL")


def test_sqlite_replace_cannot_overwrite_an_immutable_transaction(connection):
    connection.execute(insert(TransactionRow), transaction())
    with pytest.raises(IntegrityError, match="immutable"):
        with connection.begin_nested():
            connection.execute(insert(TransactionRow).prefix_with("OR REPLACE"),
                               transaction(source_key="another-source"))
    assert connection.exec_driver_sql("SELECT source_key FROM ledger_journal_transactions").scalar_one() == "one"

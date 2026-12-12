"""Storage lifecycle and preservation tests using synthetic database images."""

import sqlite3

import pytest
from sqlalchemy import inspect as sa_inspect

from a_ledger.errors import SchemaMismatch, TransactionRequired
from a_ledger.schema import inspect, install, renew_store_epoch, validate
from a_ledger.sqlite import create_sqlite_engine, write_transaction


@pytest.fixture
def connection():
    engine = create_sqlite_engine()
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def test_install_ten_tables_preserving_application_ownership(connection):
    with write_transaction(connection):
        connection.exec_driver_sql("CREATE TABLE ledger_audit_log (id TEXT PRIMARY KEY, note TEXT)")
        connection.exec_driver_sql("INSERT INTO ledger_audit_log VALUES ('business', 'original')")
        connection.exec_driver_sql("PRAGMA user_version=42")
        result = install(connection)
        assert len(result.tables) == 10
        assert result.schema_version == 2
        assert result.problems == ()
        assert install(connection).store_epoch == result.store_epoch
    with connection.begin():
        assert validate(connection).store_epoch == result.store_epoch
        assert connection.exec_driver_sql("PRAGMA user_version").scalar_one() == 42
        assert connection.exec_driver_sql("SELECT note FROM ledger_audit_log").scalar_one() == "original"


def test_install_requires_real_outer_transaction(connection):
    with pytest.raises(TransactionRequired):
        install(connection)
    assert not connection.in_transaction()


def test_failed_outer_command_rolls_back_schema_and_business_ddl(connection):
    with pytest.raises(RuntimeError):
        with write_transaction(connection):
            connection.exec_driver_sql("CREATE TABLE application_state (id TEXT)")
            install(connection)
            raise RuntimeError("candidate rejected")
    with connection.begin():
        assert sa_inspect(connection).get_table_names() == []


@pytest.mark.parametrize("damage", ["trigger", "index", "state"])
def test_validate_reports_damage_without_repair(connection, damage):
    with write_transaction(connection):
        install(connection)
        if damage == "trigger":
            connection.exec_driver_sql("DROP TRIGGER ledger_postings_update_immutable")
            connection.exec_driver_sql(
                "CREATE TRIGGER ledger_postings_update_immutable BEFORE UPDATE ON ledger_postings "
                "BEGIN SELECT 1; END"
            )
        elif damage == "index":
            connection.exec_driver_sql("DROP INDEX ledger_source_identity")
            connection.exec_driver_sql(
                "CREATE INDEX ledger_source_identity ON ledger_journal_transactions(source_key)"
            )
        else:
            connection.exec_driver_sql("UPDATE ledger_store_state SET schema_version=999")
    with connection.begin():
        before = tuple(connection.exec_driver_sql("SELECT sql FROM sqlite_master ORDER BY name"))
        with pytest.raises(SchemaMismatch):
            validate(connection)
        assert tuple(connection.exec_driver_sql("SELECT sql FROM sqlite_master ORDER BY name")) == before
        assert inspect(connection).problems


def test_epoch_renewal_is_transactional_and_reads_restored_image(connection):
    with write_transaction(connection):
        original = install(connection).store_epoch
    with pytest.raises(RuntimeError):
        with write_transaction(connection):
            assert renew_store_epoch(connection) != original
            raise RuntimeError("candidate validation failed")
    with connection.begin():
        assert inspect(connection).store_epoch == original
    snapshot = sqlite3.connect(":memory:")
    connection.connection.driver_connection.backup(snapshot)
    snapshot.execute("UPDATE ledger_store_state SET store_epoch='restored-image'")
    snapshot.commit()
    try:
        snapshot.backup(connection.connection.driver_connection)
    finally:
        snapshot.close()
    with write_transaction(connection):
        assert inspect(connection).store_epoch == "restored-image"
        renewed = renew_store_epoch(connection)
    with connection.begin():
        assert inspect(connection).store_epoch == renewed
        assert renewed not in {original, "restored-image"}


@pytest.mark.parametrize(("name", "old", "new", "problem"), [
    ("ledger_accounts", "REFERENCES ledger_portfolios (portfolio_id)",
     "REFERENCES ledger_portfolios (portfolio_id) ON DELETE CASCADE", "foreign keys"),
    ("ledger_accounts", "REFERENCES ledger_portfolios (portfolio_id)",
     "REFERENCES ledger_portfolios (portfolio_id) ON UPDATE SET NULL", "foreign keys"),
    ("ledger_accounts", "REFERENCES ledger_portfolios (portfolio_id)",
     "REFERENCES ledger_portfolios (portfolio_id) MATCH SIMPLE ON DELETE CASCADE", "foreign keys"),
    ("ledger_accounts", "REFERENCES ledger_portfolios (portfolio_id)",
     "REFERENCES ledger_portfolios (portfolio_id)\nON UPDATE CASCADE", "foreign keys"),
    ("ledger_journal_transactions", "history_note VARCHAR DEFAULT ''", "history_note VARCHAR DEFAULT 'missing'",
     "history_note"),
    ("ledger_postings", """DEFAULT '{"format":1,"items":[]}'""", """DEFAULT '{"format":2,"items":[]}'""",
     "lot_selections_json"),
])
def test_inspection_rejects_write_semantic_changes_with_unchanged_columns(connection, name, old, new, problem):
    with write_transaction(connection):
        install(connection)
        table, *dependent = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE tbl_name=? AND sql IS NOT NULL ORDER BY type!='table'", (name,)
        ).scalars()
        assert table.count(old) == 1
        connection.exec_driver_sql(f"DROP TABLE {name}")
        connection.exec_driver_sql(table.replace(old, new))
        for statement in dependent:
            connection.exec_driver_sql(statement)
        before = tuple(connection.connection.driver_connection.iterdump())
        assert any(problem in detail for detail in inspect(connection).problems)
        with pytest.raises(SchemaMismatch):
            validate(connection, depth="FULL")
        assert tuple(connection.connection.driver_connection.iterdump()) == before


def test_trigger_normalization_keeps_spaces_inside_literal_values(connection):
    with write_transaction(connection):
        install(connection)
        name = "ledger_postings_update_immutable"
        definition = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name=?", (name,)).scalar_one()
        connection.exec_driver_sql(f"DROP TRIGGER {name}")
        connection.exec_driver_sql(definition.replace(" BEFORE UPDATE", "\n    BEFORE   UPDATE"))
        validate(connection)
        connection.exec_driver_sql(f"DROP TRIGGER {name}")
        connection.exec_driver_sql(definition.replace("is immutable", "is  immutable"))
        with pytest.raises(SchemaMismatch):
            validate(connection)

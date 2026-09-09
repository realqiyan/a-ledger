"""Behavioral contract for the transaction host used by all three repositories."""

import sqlite3

import pytest
from sqlalchemy import create_engine, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from a_ledger.errors import LedgerError
from a_ledger.sqlite import create_sqlite_engine, write_transaction
from a_ledger.storage.transaction import operation


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "transaction_contract_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str]


@pytest.fixture
def connection():
    engine = create_sqlite_engine()
    with engine.connect() as conn:
        with conn.begin():
            Base.metadata.create_all(conn)
        yield conn
    engine.dispose()


def identities(connection):
    return tuple(connection.scalars(select(Record.id).order_by(Record.id)))


def test_outer_rollback_includes_released_sdk_savepoint(connection):
    with pytest.raises(RuntimeError, match="business association"):
        with write_transaction(connection):
            connection.execute(insert(Record), {"id": 1, "owner": "business"})
            with operation(connection) as session:
                session.add(Record(id=2, owner="sdk"))
            raise RuntimeError("business association failed")
    assert identities(connection) == ()


def test_failed_sdk_flush_preserves_prior_business_work_and_allows_continuation(connection):
    with write_transaction(connection):
        connection.execute(insert(Record), {"id": 1, "owner": "business"})
        with pytest.raises(IntegrityError):
            with operation(connection) as session:
                session.add(Record(id=2, owner="sdk"))
                session.flush()
                connection.execute(insert(Record), {"id": 3, "owner": "sdk-core"})
                session.add(Record(id=1, owner="duplicate"))
        assert identities(connection) == (1,)
        connection.execute(insert(Record), {"id": 4, "owner": "business-after"})
    assert identities(connection) == (1, 4)


def test_sdk_does_not_flush_callers_pending_orm_session(connection):
    with write_transaction(connection):
        with Session(bind=connection, join_transaction_mode="rollback_only") as business:
            business.add(Record(id=1, owner="business-pending"))
            with operation(connection) as session:
                session.add(Record(id=2, owner="sdk"))
            assert identities(connection) == (2,)
            business.flush()
            assert identities(connection) == (1, 2)
    assert identities(connection) == (1, 2)


def test_caller_savepoint_can_roll_back_completed_sdk_operation(connection):
    with write_transaction(connection):
        connection.execute(insert(Record), {"id": 1, "owner": "outer"})
        nested = connection.begin_nested()
        with operation(connection) as session:
            session.add(Record(id=2, owner="sdk"))
        nested.rollback()
        assert identities(connection) == (1,)
        with operation(connection) as session:
            session.add(Record(id=3, owner="sdk-after"))
    assert identities(connection) == (1, 3)


def test_no_outer_transaction_is_rejected_without_autobegin(connection):
    with pytest.raises(LedgerError, match="caller-owned"):
        with operation(connection):
            pytest.fail("operation body must not run")
    assert not connection.in_transaction()


def test_driver_legacy_logical_autobegin_is_not_a_real_transaction():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        assert connection.in_transaction()
        assert not connection.connection.driver_connection.in_transaction
        with pytest.raises(LedgerError, match="real SQLite transaction"):
            with operation(connection):
                pytest.fail("unsafe savepoint must not begin")
    engine.dispose()


def test_foreign_keys_are_required_before_sdk_write():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN")
        with pytest.raises(LedgerError, match="foreign keys"):
            with operation(connection):
                pytest.fail("foreign keys cannot be enabled inside a transaction")
    engine.dispose()


def test_read_transaction_does_not_acquire_write_lock(tmp_path):
    engine = create_sqlite_engine(tmp_path / "concurrent.db", busy_timeout_ms=10)
    with engine.connect() as reader, engine.connect() as writer:
        with reader.begin():
            Base.metadata.create_all(reader)
        with reader.begin():
            # A deferred transaction has begun but has not taken a read lock.
            assert reader.connection.driver_connection.in_transaction
            with write_transaction(writer):
                with operation(writer) as session:
                    session.add(Record(id=1, owner="writer"))
            assert identities(reader) == (1,)
    engine.dispose()


def test_write_transaction_cannot_take_over_existing_read_transaction(connection):
    with connection.begin():
        with pytest.raises(ValueError, match="without an active"):
            with write_transaction(connection):
                pytest.fail("caller transaction must not be replaced")
        assert connection.in_transaction()


def test_transaction_configuration_survives_backup_into_existing_connection(connection):
    with write_transaction(connection):
        connection.execute(insert(Record), {"id": 1, "owner": "old-image"})
    snapshot = sqlite3.connect(":memory:")
    try:
        snapshot.execute("CREATE TABLE transaction_contract_records(id INTEGER PRIMARY KEY, owner TEXT NOT NULL)")
        snapshot.execute("INSERT INTO transaction_contract_records VALUES (2, 'snapshot')")
        snapshot.commit()
        snapshot.backup(connection.connection.driver_connection)
    finally:
        snapshot.close()
    with pytest.raises(RuntimeError):
        with write_transaction(connection):
            with operation(connection) as session:
                session.add(Record(id=3, owner="new-image"))
            raise RuntimeError("rollback after restore")
    assert identities(connection) == (2,)

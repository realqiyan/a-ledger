"""SQLite transaction configuration owned explicitly by the calling application."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Connection, Engine


def create_sqlite_engine(
    database: str | Path = ":memory:",
    *,
    busy_timeout_ms: int = 5000,
    check_same_thread: bool = True,
) -> Engine:
    """Return an application-owned engine with real, explicit transactions.

    Opening a connection does not install or migrate the ledger. Dispose the
    returned engine when the application closes its store. Sharing a connection
    between threads requires application locking as well as disabling the driver
    thread check. In-memory database lifetime follows the engine's pool.
    """
    if type(busy_timeout_ms) is not int or not 0 <= busy_timeout_ms <= 2**31 - 1:
        raise ValueError("busy_timeout_ms must be a nonnegative 32-bit integer")
    if type(check_same_thread) is not bool:
        raise ValueError("check_same_thread must be a boolean")
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(database)),
        connect_args={
            "check_same_thread": check_same_thread,
            "timeout": busy_timeout_ms / 1000,
        },
    )

    @event.listens_for(engine, "connect")
    def configure(dbapi_connection, _record):
        # sqlite3 legacy control otherwise leaves SELECT/DDL/SAVEPOINT outside
        # a real transaction on supported Python versions, notably 3.11.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            # SQLite REPLACE must run the immutable rows' DELETE guards too.
            cursor.execute("PRAGMA recursive_triggers=ON")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def begin(connection):
        mode = connection.get_execution_options().get("sqlite_transaction_mode", "DEFERRED")
        if mode not in {"DEFERRED", "IMMEDIATE"}:
            raise ValueError("sqlite_transaction_mode must be DEFERRED or IMMEDIATE")
        connection.exec_driver_sql("BEGIN " + mode)

    return engine


@contextmanager
def write_transaction(connection: Connection) -> Iterator[Connection]:
    """Caller-owned serialized write transaction, covering business and SDK work.

    This context commits on success and rolls back on failure. SDK capabilities
    never invoke it; they require the caller to establish the outer transaction.
    It cannot upgrade an existing read transaction or nest inside another owner.
    """
    if connection.in_transaction():
        raise ValueError("write_transaction requires a connection without an active transaction")
    previous = connection.get_execution_options().get("sqlite_transaction_mode", "DEFERRED")
    connection.execution_options(sqlite_transaction_mode="IMMEDIATE")
    try:
        with connection.begin():
            yield connection
    finally:
        connection.execution_options(sqlite_transaction_mode=previous)

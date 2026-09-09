"""Operation failure isolation on the application's exact SQLAlchemy connection."""

from contextlib import contextmanager
import sqlite3
from typing import Iterator

from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ..errors import InvalidInput, StorageBusy, TransactionRequired


def require_transaction(connection: Connection) -> None:
    if not isinstance(connection, Connection) or connection.dialect.name != "sqlite":
        raise InvalidInput("a SQLAlchemy SQLite Connection is required")
    if connection.closed or not connection.in_transaction():
        raise TransactionRequired("write API requires a caller-owned transaction")
    native = connection.connection.driver_connection
    if not isinstance(native, sqlite3.Connection) or not native.in_transaction:
        raise TransactionRequired("a real SQLite transaction is required before an SDK savepoint")
    cursor = native.execute("PRAGMA foreign_keys")
    try:
        if cursor.fetchone()[0] != 1:
            raise InvalidInput("SQLite foreign keys must be enabled before the transaction")
    finally:
        cursor.close()


@contextmanager
def operation(connection: Connection) -> Iterator[Session]:
    """Isolate both ORM and Core writes without flushing a business Session.

    The Connection savepoint encloses every statement on that connection. The
    private Session joins it; only this context releases it. Closing this Session
    leaves the caller's outer transaction and any caller-owned savepoint intact.
    """
    require_transaction(connection)
    try:
        with connection.begin_nested():
            with Session(
                bind=connection,
                join_transaction_mode="rollback_only",
                autoflush=False,
                expire_on_commit=False,
            ) as session:
                yield session
                session.flush()
    except OperationalError as exc:
        if getattr(exc.orig, "sqlite_errorcode", 0) & 0xFF in {
            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
        }:
            raise StorageBusy("SQLite storage is busy; retry the complete caller transaction") from exc
        raise

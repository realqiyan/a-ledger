"""Composition of the accounting capabilities over one caller-owned connection."""

import sqlite3

from sqlalchemy.engine import Connection

from .accounts.service import Accounts
from .errors import InvalidInput
from .journal.service import Journal
from .queries.interface import Queries
from .storage.sqlite.queries import SQLiteQueries
from .reservations.service import Reservations


class Ledger:
    """Embedded accounting; no engine, schema or transaction lifetime ownership."""

    __slots__ = ("accounts", "journal", "reservations", "queries")
    queries: Queries

    def __init__(self, connection: Connection):
        if not isinstance(connection, Connection) or connection.closed or connection.dialect.name != "sqlite":
            raise InvalidInput("Ledger requires an open SQLAlchemy SQLite Connection")
        native = connection.connection.driver_connection
        if not isinstance(native, sqlite3.Connection):
            raise InvalidInput("Ledger requires the sqlite3 SQLAlchemy driver")
        cursor = native.execute("PRAGMA foreign_keys")
        try:
            if cursor.fetchone()[0] != 1:
                raise InvalidInput("SQLite foreign keys must be enabled before constructing Ledger")
        finally:
            cursor.close()
        self.accounts = Accounts(connection)
        self.journal = Journal(connection)
        self.queries = SQLiteQueries(connection)
        self.reservations = Reservations(connection, self.queries)

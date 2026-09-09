"""Shared synthetic fixtures for the new accounting capabilities."""

import pytest

from a_ledger.facade import Ledger
from a_ledger.schema import install
from a_ledger.sqlite import create_sqlite_engine, write_transaction


@pytest.fixture
def book():
    engine = create_sqlite_engine()
    with engine.connect() as connection:
        with write_transaction(connection):
            install(connection)
            ledger = Ledger(connection)
            accounts = ledger.accounts
            accounts.create_portfolio("p", code="portfolio", currency="CNY")
            for name in ("cash", "stock", "fee"):
                accounts.create_account(name, portfolio_id="p", code=name, category="ASSET")
            yield ledger.journal, accounts, connection
    engine.dispose()

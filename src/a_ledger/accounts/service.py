"""Identity lifecycle; accounting units and ownership cannot be reinterpreted."""

from dataclasses import replace

from ..errors import IdentityConflict, InvalidInput, NotFound, ScopeMismatch
from ..storage.sqlite.account_repository import account_operation
from ..storage.sqlite.base import now
from ..validation import identifier, integer
from .types import Account, Portfolio


_UNSET = object()


def require_portfolio(store, portfolio_id):
    value = store.portfolio(portfolio_id)
    if value is None:
        raise NotFound("portfolio does not exist", portfolio_id=portfolio_id)
    return value


class Accounts:
    def __init__(self, connection):
        self._connection = connection

    def create_portfolio(self, portfolio_id, *, code, currency, minor_unit=2) -> Portfolio:
        identifier(portfolio_id, "portfolio identity")
        identifier(code, "portfolio code")
        if not isinstance(currency, str) or len(currency) != 3 or not currency.isascii() or not currency.isalpha() or not currency.isupper():
            raise InvalidInput("currency must be an uppercase three-letter code")
        integer(minor_unit, "minor unit", minimum=0)
        with account_operation(self._connection) as store:
            existing = store.portfolio(portfolio_id)
            if existing is not None:
                if (existing.code, existing.currency, existing.minor_unit) != (code, currency, minor_unit):
                    raise IdentityConflict("portfolio identity already has different accounting units or code")
                return existing
            result = Portfolio(portfolio_id, code, currency, minor_unit, "ACTIVE", now())
            store.add_portfolio(result)
            return result

    def create_account(self, account_id, *, portfolio_id, code, category, name=None) -> Account:
        identifier(account_id, "account identity")
        identifier(portfolio_id, "portfolio identity")
        identifier(code, "account code")
        if not isinstance(category, str) or category not in {"ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"}:
            raise InvalidInput("unknown account category")
        if name is not None and not isinstance(name, str):
            raise InvalidInput("account name must be text or absent")
        with account_operation(self._connection) as store:
            portfolio = require_portfolio(store, portfolio_id)
            existing = store.account(account_id)
            if existing is not None:
                if (existing.portfolio_id, existing.code, existing.category, existing.name) != (portfolio_id, code, category, name):
                    raise IdentityConflict("account identity already has different attributes")
                return existing
            if portfolio.status != "ACTIVE":
                raise InvalidInput("archived portfolio cannot create accounts")
            result = Account(account_id, portfolio_id, code, category, portfolio.currency, name, now())
            store.add_account(result)
            return result

    def update_labels(self, portfolio_id, *, portfolio_code=None, account_id=None, account_code=None, account_name=_UNSET):
        if portfolio_code is not None:
            identifier(portfolio_code, "portfolio code")
        if account_code is not None:
            identifier(account_code, "account code")
        if account_name is not _UNSET and account_name is not None and not isinstance(account_name, str):
            raise InvalidInput("account name must be text or absent")
        if account_id is None and (account_code is not None or account_name is not _UNSET):
            raise InvalidInput("account label changes require account identity")
        with account_operation(self._connection) as store:
            portfolio = require_portfolio(store, portfolio_id)
            if portfolio_code is not None and portfolio.code != portfolio_code:
                store.change_portfolio_labels_or_status(replace(portfolio, code=portfolio_code))
            if account_id is not None:
                account = store.account(account_id)
                if account is None:
                    raise NotFound("account does not exist", account_id=account_id)
                if account.portfolio_id != portfolio_id:
                    raise ScopeMismatch("account belongs to a different portfolio")
                updated = replace(account, code=account_code or account.code,
                                  name=account.name if account_name is _UNSET else account_name)
                if updated != account:
                    store.change_account_labels(updated)

    def archive_portfolio(self, portfolio_id) -> Portfolio:
        with account_operation(self._connection) as store:
            portfolio = require_portfolio(store, portfolio_id)
            if portfolio.status != "ARCHIVED":
                portfolio = replace(portfolio, status="ARCHIVED")
                store.change_portfolio_labels_or_status(portfolio)
            return portfolio

    def delete_empty_portfolio(self, portfolio_id) -> bool:
        with account_operation(self._connection) as store:
            if store.portfolio(portfolio_id) is None:
                return False
            if store.has_retained_history(portfolio_id):
                raise InvalidInput("portfolio has immutable history, reservations, audit or receipts")
            store.delete_empty(portfolio_id)
            return True

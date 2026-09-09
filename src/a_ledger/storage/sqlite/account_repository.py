"""Identity persistence; ORM instances never cross this repository boundary."""

from contextlib import contextmanager

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from ...accounts.types import Account, Portfolio
from ...errors import IdentityConflict
from ..transaction import operation
from .base import identity
from .control_models import AuditRow, ReceiptRow, ReservationRow
from .core_models import AccountRow, PortfolioRow, TransactionRow


@contextmanager
def account_operation(connection):
    try:
        with operation(connection) as session:
            yield AccountRepository(connection, session)
    except IntegrityError as exc:
        raise IdentityConflict("account or portfolio identity/code conflicts with existing storage") from exc


class AccountRepository:
    def __init__(self, connection, session):
        self._connection, self._session = connection, session

    def portfolio(self, portfolio_id):
        row = self._session.get(PortfolioRow, portfolio_id)
        return None if row is None else Portfolio(row.portfolio_id, row.code, row.currency, row.minor_unit, row.status, row.created_at)

    def account(self, account_id):
        row = self._session.get(AccountRow, account_id)
        if row is None:
            return None
        portfolio = self._session.get(PortfolioRow, row.portfolio_id)
        return Account(row.account_id, row.portfolio_id, row.code, row.category, portfolio.currency, row.name, row.created_at)

    def add_portfolio(self, value):
        token = identity()
        self._session.add(PortfolioRow(
            portfolio_id=value.portfolio_id, code=value.code, currency=value.currency, minor_unit=value.minor_unit,
            status=value.status, created_at=value.created_at, journal_token=token, projection_token=token, state_token=identity(),
        ))

    def add_account(self, value):
        self._session.add(AccountRow(account_id=value.account_id, portfolio_id=value.portfolio_id, code=value.code,
                                     category=value.category, name=value.name, created_at=value.created_at))
        self._session.get(PortfolioRow, value.portfolio_id).state_token = identity()

    def change_portfolio_labels_or_status(self, value):
        row = self._session.get(PortfolioRow, value.portfolio_id)
        row.code, row.status, row.state_token = value.code, value.status, identity()

    def change_account_labels(self, value):
        row = self._session.get(AccountRow, value.account_id)
        row.code, row.name = value.code, value.name
        self._session.get(PortfolioRow, value.portfolio_id).state_token = identity()

    def has_retained_history(self, portfolio_id):
        return any(self._connection.execute(select(model.portfolio_id).where(
            model.portfolio_id == portfolio_id,
        ).limit(1)).first() is not None for model in (TransactionRow, ReservationRow, AuditRow, ReceiptRow))

    def delete_empty(self, portfolio_id):
        self._connection.execute(delete(AccountRow).where(AccountRow.portfolio_id == portfolio_id))
        self._session.delete(self._session.get(PortfolioRow, portfolio_id))

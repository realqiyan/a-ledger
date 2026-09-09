"""Reservation persistence returns detached authorizations, never ORM entities."""

from contextlib import contextmanager
from dataclasses import asdict

from sqlalchemy import select

from ..transaction import operation
from .account_repository import AccountRepository
from .base import identity
from .control_models import ReservationRow
from .core_models import PortfolioRow
from .reservation_read import read_reservation


@contextmanager
def reservation_operation(connection):
    with operation(connection) as session:
        yield ReservationRepository(connection, session)


class ReservationRepository:
    def __init__(self, connection, session):
        self._session = session
        self.accounts = AccountRepository(connection, session)

    @staticmethod
    def _value(row):
        return None if row is None else read_reservation({
            column.name: getattr(row, column.name) for column in ReservationRow.__table__.columns
        })

    def find_source(self, portfolio_id, source):
        row = self._session.scalar(select(ReservationRow).where(
            ReservationRow.portfolio_id == portfolio_id, ReservationRow.source_namespace == source.namespace,
            ReservationRow.source_key == source.key,
        ))
        return None if row is None else (self._value(row), row.input_digest)

    def get(self, reservation_id):
        return self._value(self._session.get(ReservationRow, reservation_id))

    def add(self, value, input_digest):
        fields = asdict(value)
        source = fields.pop("source")
        self._session.add(ReservationRow(**fields, source_namespace=source["namespace"], source_key=source["key"],
                                         input_digest=input_digest))
        self._changed(value.portfolio_id)

    def settle(self, value):
        row = self._session.get(ReservationRow, value.reservation_id)
        row.status, row.updated_at = value.status, value.updated_at
        row.consumed_amount_minor, row.consumed_quantity = value.consumed_amount_minor, value.consumed_quantity
        self._changed(value.portfolio_id)

    def _changed(self, portfolio_id):
        self._session.get(PortfolioRow, portfolio_id).state_token = identity()
        self._session.flush()

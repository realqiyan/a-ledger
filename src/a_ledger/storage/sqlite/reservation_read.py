"""Detached reservation reads for admission and historical coverage checks."""

from sqlalchemy import select

from ...domain.journal import SourceIdentity
from ...reservations.types import ReservationRecord
from .control_models import ReservationRow


def read_reservation(row):
    return ReservationRecord(
        row["reservation_id"], row["portfolio_id"], row["account_id"], row["kind"], row["status"],
        SourceIdentity(row["source_namespace"], row["source_key"]), row["amount_minor"],
        row["supplemental_availability_minor"], row["instrument_code"], row["quantity"],
        row["consumed_amount_minor"], row["consumed_quantity"], row["created_at"], row["updated_at"],
    )


def active_reservations(connection, portfolio_id):
    return tuple(read_reservation(row) for row in connection.execute(select(ReservationRow.__table__).where(
        ReservationRow.portfolio_id == portfolio_id, ReservationRow.status == "ACTIVE",
    )).mappings())

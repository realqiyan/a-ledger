"""Reservation authorization and terminal settlement, separate from journal facts."""

from dataclasses import dataclass

from ..domain.journal import SourceIdentity


@dataclass(frozen=True, slots=True)
class ReservationRecord:
    reservation_id: str
    portfolio_id: str
    account_id: str
    kind: str
    status: str
    source: SourceIdentity
    amount_minor: int | None
    supplemental_availability_minor: int
    instrument_code: str | None
    quantity: int | None
    consumed_amount_minor: int | None
    consumed_quantity: int | None
    created_at: str
    updated_at: str

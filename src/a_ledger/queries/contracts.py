"""Reservation availability, audit envelopes and public identity checks."""

from dataclasses import dataclass
from typing import Mapping

from ..domain.immutable import freeze
from ..errors import InvalidInput
from ..validation import identifier


@dataclass(frozen=True, slots=True)
class AvailabilityRequest:
    account_id: str
    instrument_code: str | None = None

    def __post_init__(self):
        identifier(self.account_id, "account identity")
        if self.instrument_code is not None:
            identifier(self.instrument_code, "instrument identity")


@dataclass(frozen=True, slots=True)
class Availability:
    account_id: str
    instrument_code: str | None
    balance_minor: int
    net_quantity: int
    positive_open_quantity: int
    reserved_amount_minor: int
    reserved_quantity: int
    available_amount_minor: int
    available_quantity: int


@dataclass(frozen=True, slots=True)
class LedgerReference:
    kind: str
    identity: str
    portfolio_id: str
    root_transaction_id: str | None = None
    transaction_id: str | None = None
    account_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.kind, str) or self.kind not in {"PORTFOLIO", "ACCOUNT", "ROOT", "TRANSACTION", "POSTING", "LOT", "RESERVATION"}:
            raise InvalidInput("unknown ledger reference kind")
        identifier(self.identity, "referenced identity")
        identifier(self.portfolio_id, "referenced portfolio")
        for field in ("root_transaction_id", "transaction_id", "account_id"):
            value = getattr(self, field)
            if value is not None:
                identifier(value, field)


@dataclass(frozen=True, slots=True)
class ReferenceValidation:
    reference: LedgerReference
    valid: bool
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class AuditEvent:
    audit_id: str
    portfolio_id: str | None
    action: str
    entity_kind: str
    entity_id: str
    command_namespace: str | None
    command_key: str | None
    reason: str
    details: Mapping[str, object]
    recorded_at: str

    def __post_init__(self):
        object.__setattr__(self, "details", freeze(self.details))

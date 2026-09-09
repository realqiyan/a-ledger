"""Pure replay inputs and integer results with exact accounting provenance."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from .journal import TransactionInput


@dataclass(frozen=True, slots=True)
class ReplayTransaction:
    portfolio_id: str
    currency: str
    root_transaction_id: str
    transaction_id: str
    ordering_key: str
    facts: TransactionInput
    posting_ids: tuple[str, ...]

    def __post_init__(self):
        object.__setattr__(self, "posting_ids", tuple(self.posting_ids))


@dataclass(frozen=True, slots=True)
class ProjectionLot:
    lot_id: str
    portfolio_id: str
    account_id: str
    instrument_code: str
    root_transaction_id: str
    opening_transaction_id: str
    opening_posting_id: str
    posting_key: str
    business_date: str
    occurred_at: str
    sequence: int
    ordering_key: str
    quantity: int
    amount_minor: int
    fee_minor: int
    original_quantity: int
    original_amount_minor: int
    original_fee_minor: int
    price_scaled: int | None
    price_scale: int | None
    rounding: str
    fee_rounding: str
    fee_basis: str
    cost_includes_fee: bool

    @property
    def cost_minor(self) -> int:
        return self.amount_minor + self.fee_minor if self.cost_includes_fee else abs(self.amount_minor)


@dataclass(frozen=True, slots=True)
class Consumption:
    portfolio_id: str
    closing_root_transaction_id: str
    closing_transaction_id: str
    closing_posting_id: str
    closing_posting_key: str
    ordinal: int
    opening_root_transaction_id: str
    opening_transaction_id: str
    opening_posting_id: str
    opening_posting_key: str
    lot_id: str
    quantity: int
    open_amount_minor: int
    close_amount_minor: int
    open_fee_minor: int
    close_fee_minor: int

    @property
    def realized_pnl_minor(self) -> int:
        return -(self.open_amount_minor + self.close_amount_minor + self.open_fee_minor + self.close_fee_minor)


@dataclass(frozen=True, slots=True)
class AccountingProjection:
    account_balances: Mapping[str, int]
    acquisitions: tuple[ProjectionLot, ...]
    remaining_lots: tuple[ProjectionLot, ...]
    consumptions: tuple[Consumption, ...]

    def __post_init__(self):
        object.__setattr__(self, "account_balances", MappingProxyType(dict(self.account_balances)))
        for field in ("acquisitions", "remaining_lots", "consumptions"):
            object.__setattr__(self, field, tuple(getattr(self, field)))

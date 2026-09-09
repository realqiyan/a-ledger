"""Portfolio and account identity values, independent of ORM mappings."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Portfolio:
    portfolio_id: str
    code: str
    currency: str
    minor_unit: int
    status: str
    created_at: str


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    portfolio_id: str
    code: str
    category: str
    currency: str
    name: str | None
    created_at: str

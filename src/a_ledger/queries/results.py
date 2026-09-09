"""Pages and batch lookup results distinguish missing identities explicitly."""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Generic, Mapping, TypeVar

from ..domain.records import TransactionRecord
from ..domain.projection import ProjectionLot
from ..domain.records import PostingRecord


Key = TypeVar("Key")
Value = TypeVar("Value")


@dataclass(frozen=True, slots=True)
class Page(Generic[Value]):
    items: tuple[Value, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class ConsumptionTotals:
    match_count: int
    quantity: int
    open_amount_minor: int
    close_amount_minor: int
    open_fee_minor: int
    close_fee_minor: int
    realized_pnl_minor: int


@dataclass(frozen=True, slots=True)
class JournalSummary:
    root_count: int
    posting_count: int


@dataclass(frozen=True, slots=True)
class BatchLookup(Generic[Key, Value]):
    items: Mapping[Key, Value]
    missing: tuple[Key, ...]

    def __post_init__(self):
        object.__setattr__(self, "items", MappingProxyType(dict(self.items)))
        object.__setattr__(self, "missing", tuple(self.missing))


@dataclass(frozen=True, slots=True)
class RootState:
    root_transaction_id: str
    status: str
    transaction: TransactionRecord | None


@dataclass(frozen=True, slots=True)
class JournalRow:
    root_transaction_id: str
    status: str
    transaction: TransactionRecord

    @property
    def portfolio_id(self) -> str:
        return self.transaction.portfolio_id

    @property
    def display_transaction_id(self) -> str:
        return self.transaction.transaction_id

    @property
    def effective_transaction_id(self) -> str | None:
        return self.transaction.transaction_id if self.status == "ACTIVE" else None

    @property
    def has_corrections(self) -> bool:
        return self.status == "REVERSED" or self.transaction.transaction_id != self.root_transaction_id


@dataclass(frozen=True, slots=True)
class AccountActivity:
    account_id: str
    debit_minor: int
    credit_minor: int
    net_minor: int
    posting_count: int = 0


@dataclass(frozen=True, slots=True)
class LotRecord:
    lot_id: str
    status: str
    lot: ProjectionLot | None
    last_known_posting: PostingRecord | None


@dataclass(frozen=True, slots=True)
class Position:
    account_id: str
    instrument_code: str
    net_quantity: int
    positive_open_quantity: int
    negative_open_quantity: int
    amount_minor: int
    fee_minor: int
    cost_minor: int

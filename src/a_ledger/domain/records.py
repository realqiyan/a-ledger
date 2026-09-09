"""Detached public accounting records. Access never performs lazy SQL."""

from dataclasses import dataclass

from ..errors import InvalidInput
from .journal import LotPolicy, PostingInput, Price, SourceIdentity, TransactionInput


@dataclass(frozen=True, slots=True)
class PostingRecord:
    posting_id: str
    portfolio_id: str
    transaction_id: str
    posting_key: str
    ordinal: int
    account_id: str
    amount_minor: int
    instrument_code: str | None
    quantity_delta: int
    price: Price | None
    lot: LotPolicy | None
    reverses_posting_id: str | None


@dataclass(frozen=True, slots=True)
class TransactionRecord:
    transaction_id: str
    portfolio_id: str
    root_transaction_id: str
    kind: str
    reverses_transaction_id: str | None
    replaces_transaction_id: str | None
    source: SourceIdentity
    event_code: str
    business_date: str
    occurred_at: str | None
    sequence: int | None
    ordering_key: str
    reason: str
    recorded_at: str
    postings: tuple[PostingRecord, ...]
    history_note: str = ""
    legacy_source: SourceIdentity | None = None

    def accounting_input(self) -> TransactionInput:
        """Return explicit facts for replay or correction of a POSTED transaction."""
        if self.history_note:
            raise InvalidInput("historical accounting input is incomplete", transaction_id=self.transaction_id,
                               history_note=self.history_note)
        if self.kind != "POSTED":
            raise InvalidInput("a physical reversal cannot be replayed as a business fact")
        return TransactionInput(self.event_code, self.business_date, self.occurred_at, tuple(
            PostingInput(item.posting_key, item.account_id, item.amount_minor, item.instrument_code,
                         item.quantity_delta, item.price, item.lot) for item in self.postings
        ), self.sequence)

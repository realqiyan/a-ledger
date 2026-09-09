"""Detached batch receipts and transient preview effects."""

from dataclasses import dataclass

from ..domain.projection import AccountingProjection
from ..domain.journal import CommandKey


@dataclass(frozen=True, slots=True)
class PostingIdentity:
    posting_key: str
    ordinal: int
    posting_id: str


@dataclass(frozen=True, slots=True)
class CreatedTransaction:
    transaction_id: str
    kind: str
    postings: tuple[PostingIdentity, ...]


@dataclass(frozen=True, slots=True)
class ItemResult:
    item_key: str
    status: str
    root_transaction_id: str
    original_transaction_id: str
    created_transactions: tuple[CreatedTransaction, ...]


@dataclass(frozen=True, slots=True)
class BatchResult:
    portfolio_id: str
    command: CommandKey
    items: tuple[ItemResult, ...]
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class PreviewGuard:
    evidence: str


@dataclass(frozen=True, slots=True)
class PreviewEffect:
    item_key: str
    action: str
    root_transaction_id: str | None
    status: str


@dataclass(frozen=True, slots=True)
class JournalPreview:
    input_digest: str
    guard: PreviewGuard
    effects: tuple[PreviewEffect, ...]
    before: AccountingProjection
    after: AccountingProjection

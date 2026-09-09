"""Immutable journal commands. Accounting identities are opaque public strings."""

from dataclasses import dataclass
from decimal import Decimal

from ..errors import InvalidInput, UnbalancedTransaction
from ..validation import calendar_date, identifier, immutable_sequence, integer, occurrence


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    namespace: str
    key: str

    def __post_init__(self):
        identifier(self.namespace, "source namespace")
        identifier(self.key, "source key")


@dataclass(frozen=True, slots=True)
class CommandKey:
    namespace: str
    key: str

    def __post_init__(self):
        identifier(self.namespace, "command namespace")
        identifier(self.key, "command key")


@dataclass(frozen=True, slots=True)
class Price:
    scaled: int
    scale: int

    def __post_init__(self):
        integer(self.scaled, "price", minimum=0)
        integer(self.scale, "price scale", minimum=1)

    def as_decimal(self) -> Decimal:
        return Decimal(self.scaled) / Decimal(self.scale)


@dataclass(frozen=True, slots=True)
class LotSelection:
    lot_id: str
    quantity: int

    def __post_init__(self):
        identifier(self.lot_id, "selected lot identity")
        integer(self.quantity, "selected quantity", minimum=1)


@dataclass(frozen=True, slots=True)
class LotPolicy:
    operation: str
    fee_minor: int
    rounding: str
    fee_rounding: str
    fee_basis: str
    cost_includes_fee: bool
    selections: tuple[LotSelection, ...] = ()
    lot_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "selections", immutable_sequence(self.selections, "lot selections"))
        if not isinstance(self.operation, str) or self.operation not in {"OPEN", "CLOSE", "NET"}:
            raise InvalidInput("unknown lot operation")
        integer(self.fee_minor, "fee", minimum=0)
        if (not isinstance(self.rounding, str) or not isinstance(self.fee_rounding, str)
                or self.rounding not in {"FLOOR", "HALF_EVEN"} or self.fee_rounding not in {"FLOOR", "HALF_EVEN"}):
            raise InvalidInput("unknown allocation rounding")
        if not isinstance(self.fee_basis, str) or self.fee_basis not in {"ORIGINAL", "REMAINING"}:
            raise InvalidInput("unknown fee allocation basis")
        if self.fee_basis == "ORIGINAL" and self.fee_rounding != "FLOOR":
            raise InvalidInput("ORIGINAL fee allocation requires FLOOR")
        if type(self.cost_includes_fee) is not bool:
            raise InvalidInput("cost_includes_fee must be a boolean")
        if self.lot_id is not None:
            identifier(self.lot_id, "lot identity")
            if self.operation == "CLOSE":
                raise InvalidInput("CLOSE cannot assign an opening lot identity")
        if any(not isinstance(item, LotSelection) for item in self.selections):
            raise InvalidInput("selections must contain LotSelection values")
        if self.selections and self.operation != "CLOSE":
            raise InvalidInput("explicit selections require CLOSE")
        if len({item.lot_id for item in self.selections}) != len(self.selections):
            raise InvalidInput("duplicate explicit lot selection")


@dataclass(frozen=True, slots=True)
class PostingInput:
    posting_key: str
    account_id: str
    amount_minor: int
    instrument_code: str | None = None
    quantity_delta: int = 0
    price: Price | None = None
    lot: LotPolicy | None = None

    def __post_init__(self):
        identifier(self.posting_key, "posting key")
        identifier(self.account_id, "account identity")
        integer(self.amount_minor, "amount")
        integer(self.quantity_delta, "quantity")
        if self.instrument_code is not None:
            identifier(self.instrument_code, "instrument identity")
        if self.price is not None and not isinstance(self.price, Price):
            raise InvalidInput("price must be a Price value")
        if self.quantity_delta:
            if self.instrument_code is None or not isinstance(self.lot, LotPolicy):
                raise InvalidInput("quantity posting requires instrument and explicit lot policy")
            if self.quantity_delta * self.amount_minor < 0:
                raise InvalidInput("consideration and quantity must have consistent signs")
            if self.lot.selections and sum(item.quantity for item in self.lot.selections) != abs(self.quantity_delta):
                raise InvalidInput("explicit selections must cover the posting quantity")
        elif self.lot is not None:
            raise InvalidInput("zero quantity cannot carry a lot policy")


@dataclass(frozen=True, slots=True)
class TransactionInput:
    event_code: str
    business_date: str
    occurred_at: str
    postings: tuple[PostingInput, ...]
    sequence: int = 0

    def __post_init__(self):
        identifier(self.event_code, "event code")
        calendar_date(self.business_date)
        occurrence(self.occurred_at)
        integer(self.sequence, "sequence")
        object.__setattr__(self, "postings", immutable_sequence(self.postings, "postings"))
        if not self.postings or any(not isinstance(item, PostingInput) for item in self.postings):
            raise InvalidInput("transaction requires PostingInput values")
        if len({item.posting_key for item in self.postings}) != len(self.postings):
            raise InvalidInput("posting keys must be unique")
        if sum(item.amount_minor for item in self.postings) != 0:
            raise UnbalancedTransaction("posting amounts must sum to zero")


@dataclass(frozen=True, slots=True)
class Post:
    item_key: str
    source: SourceIdentity
    facts: TransactionInput

    def __post_init__(self):
        identifier(self.item_key, "item key")
        if not isinstance(self.source, SourceIdentity) or not isinstance(self.facts, TransactionInput):
            raise InvalidInput("post requires a source and accounting facts")


@dataclass(frozen=True, slots=True)
class Replace:
    item_key: str
    target_transaction_id: str
    facts: TransactionInput
    reason: str

    def __post_init__(self):
        identifier(self.item_key, "item key")
        identifier(self.target_transaction_id, "target transaction")
        if not isinstance(self.facts, TransactionInput) or not isinstance(self.reason, str):
            raise InvalidInput("replacement requires accounting facts and a text reason")


@dataclass(frozen=True, slots=True)
class Reverse:
    item_key: str
    target_transaction_id: str
    reason: str

    def __post_init__(self):
        identifier(self.item_key, "item key")
        identifier(self.target_transaction_id, "target transaction")
        if not isinstance(self.reason, str):
            raise InvalidInput("reversal reason must be text")


@dataclass(frozen=True, slots=True)
class JournalBatch:
    portfolio_id: str
    command: CommandKey
    actions: tuple[Post | Replace | Reverse, ...]

    def __post_init__(self):
        identifier(self.portfolio_id, "portfolio identity")
        if not isinstance(self.command, CommandKey):
            raise InvalidInput("batch requires a command identity")
        object.__setattr__(self, "actions", immutable_sequence(self.actions, "actions"))
        if not self.actions or any(not isinstance(item, (Post, Replace, Reverse)) for item in self.actions):
            raise InvalidInput("batch requires journal actions")
        if len({item.item_key for item in self.actions}) != len(self.actions):
            raise InvalidInput("batch item keys must be unique")

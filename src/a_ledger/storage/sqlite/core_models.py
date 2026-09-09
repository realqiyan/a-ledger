"""Four accounting entities. No relationships can lazily load other entities."""

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, integer_check


class PortfolioRow(Base):
    __tablename__ = "ledger_portfolios"

    portfolio_id: Mapped[str] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(unique=True)
    currency: Mapped[str]
    minor_unit: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[str]
    journal_token: Mapped[str]
    state_token: Mapped[str]
    projection_token: Mapped[str]

    __table_args__ = (
        integer_check("minor_unit", minimum=0),
        CheckConstraint("status IN ('ACTIVE','ARCHIVED')"),
    )


class AccountRow(Base):
    __tablename__ = "ledger_accounts"

    account_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(ForeignKey("ledger_portfolios.portfolio_id"))
    code: Mapped[str]
    category: Mapped[str]
    name: Mapped[str | None]
    created_at: Mapped[str]

    __table_args__ = (
        UniqueConstraint("portfolio_id", "code"),
        UniqueConstraint("account_id", "portfolio_id"),
        CheckConstraint("category IN ('ASSET','LIABILITY','EQUITY','INCOME','EXPENSE')"),
    )


class TransactionRow(Base):
    __tablename__ = "ledger_journal_transactions"

    transaction_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(ForeignKey("ledger_portfolios.portfolio_id"))
    root_transaction_id: Mapped[str]
    kind: Mapped[str]
    reverses_transaction_id: Mapped[str | None]
    replaces_transaction_id: Mapped[str | None]
    event_code: Mapped[str]
    business_date: Mapped[str]
    occurred_at: Mapped[str | None]
    occurred_order: Mapped[str | None]
    sequence: Mapped[int | None]
    ordering_key: Mapped[str]
    source_namespace: Mapped[str | None]
    source_key: Mapped[str | None]
    input_digest: Mapped[str | None]
    history_note: Mapped[str] = mapped_column(server_default="")
    legacy_source_namespace: Mapped[str | None]
    legacy_source_key: Mapped[str | None]
    reason: Mapped[str] = mapped_column(server_default="")
    recorded_at: Mapped[str]
    record_order: Mapped[int] = mapped_column(unique=True)

    __table_args__ = (
        UniqueConstraint("transaction_id", "portfolio_id"),
        UniqueConstraint("transaction_id", "root_transaction_id", "portfolio_id"),
        ForeignKeyConstraint(
            ["root_transaction_id", "portfolio_id"],
            ["ledger_journal_transactions.transaction_id", "ledger_journal_transactions.portfolio_id"],
        ),
        *(ForeignKeyConstraint(
            [field, "root_transaction_id", "portfolio_id"],
            ["ledger_journal_transactions.transaction_id",
             "ledger_journal_transactions.root_transaction_id",
             "ledger_journal_transactions.portfolio_id"],
        ) for field in ("reverses_transaction_id", "replaces_transaction_id")),
        integer_check("sequence", nullable=True),
        CheckConstraint("(history_note='' AND occurred_at IS NOT NULL AND occurred_order IS NOT NULL "
                        "AND sequence IS NOT NULL) OR (length(history_note)>0 AND occurred_at IS NULL "
                        "AND occurred_order IS NULL AND sequence IS NULL)"),
        CheckConstraint("(legacy_source_namespace IS NULL AND legacy_source_key IS NULL) OR "
                        "(legacy_source_namespace IS NOT NULL AND legacy_source_key IS NOT NULL "
                        "AND length(legacy_source_namespace)>0 AND length(legacy_source_key)>0)"),
        integer_check("record_order", minimum=1),
        CheckConstraint(
            "(kind='REVERSAL' AND reverses_transaction_id IS NOT NULL "
            "AND replaces_transaction_id IS NULL AND transaction_id<>root_transaction_id) OR "
            "(kind='POSTED' AND reverses_transaction_id IS NULL AND "
            "((transaction_id=root_transaction_id AND replaces_transaction_id IS NULL) OR "
            "(transaction_id<>root_transaction_id AND replaces_transaction_id IS NOT NULL)))"
        ),
        CheckConstraint(
            "(transaction_id=root_transaction_id AND source_namespace IS NOT NULL "
            "AND length(source_namespace)>0 AND source_key IS NOT NULL "
            "AND length(source_key)>0 AND ((history_note='' AND input_digest IS NOT NULL) "
            "OR (length(history_note)>0 AND input_digest IS NULL))) OR "
            "(transaction_id<>root_transaction_id AND source_namespace IS NULL "
            "AND source_key IS NULL AND input_digest IS NULL)"
        ),
        Index("ledger_source_identity", "portfolio_id", "source_namespace", "source_key",
              unique=True, sqlite_where=text("transaction_id=root_transaction_id")),
        Index("ledger_root_order_identity", "portfolio_id", "ordering_key",
              unique=True, sqlite_where=text("transaction_id=root_transaction_id")),
        Index("ledger_one_reversal", "reverses_transaction_id", unique=True,
              sqlite_where=text("reverses_transaction_id IS NOT NULL")),
        Index("ledger_one_replacement", "replaces_transaction_id", unique=True,
              sqlite_where=text("replaces_transaction_id IS NOT NULL")),
        Index("ledger_journal_root", "portfolio_id", "root_transaction_id", "record_order"),
        Index("ledger_journal_economic_order", "portfolio_id", "business_date", "occurred_order",
              "sequence", "ordering_key"),
    )


class PostingRow(Base):
    __tablename__ = "ledger_postings"

    posting_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str]
    transaction_id: Mapped[str]
    account_id: Mapped[str]
    posting_key: Mapped[str]
    ordinal: Mapped[int]
    amount_minor: Mapped[int]
    instrument_code: Mapped[str | None]
    quantity_delta: Mapped[int]
    price_scaled: Mapped[int | None]
    price_scale: Mapped[int | None]
    reverses_posting_id: Mapped[str | None]
    lot_operation: Mapped[str | None]
    lot_id: Mapped[str | None]
    fee_minor: Mapped[int | None]
    rounding: Mapped[str | None]
    fee_rounding: Mapped[str | None]
    fee_basis: Mapped[str | None]
    cost_includes_fee: Mapped[int | None]
    lot_selections_json: Mapped[str] = mapped_column(server_default='{"format":1,"items":[]}')
    created_at: Mapped[str]

    __table_args__ = (
        UniqueConstraint("posting_id", "portfolio_id"),
        UniqueConstraint("posting_id", "transaction_id"),
        UniqueConstraint("transaction_id", "posting_key"),
        UniqueConstraint("transaction_id", "ordinal"),
        ForeignKeyConstraint(["transaction_id", "portfolio_id"],
                             ["ledger_journal_transactions.transaction_id",
                              "ledger_journal_transactions.portfolio_id"]),
        ForeignKeyConstraint(["account_id", "portfolio_id"],
                             ["ledger_accounts.account_id", "ledger_accounts.portfolio_id"]),
        ForeignKeyConstraint(["reverses_posting_id", "portfolio_id"],
                             ["ledger_postings.posting_id", "ledger_postings.portfolio_id"]),
        integer_check("ordinal", minimum=0),
        integer_check("amount_minor"),
        integer_check("quantity_delta"),
        integer_check("fee_minor", nullable=True, minimum=0),
        integer_check("price_scaled", nullable=True, minimum=0),
        integer_check("price_scale", nullable=True, minimum=1),
        CheckConstraint("length(posting_key)>0"),
        CheckConstraint("quantity_delta=0 OR (instrument_code IS NOT NULL AND length(instrument_code)>0)"),
        CheckConstraint("(price_scaled IS NULL) = (price_scale IS NULL)"),
        CheckConstraint("lot_operation IN ('OPEN','CLOSE','NET')"),
        CheckConstraint("rounding IN ('FLOOR','HALF_EVEN')"),
        CheckConstraint("fee_rounding IN ('FLOOR','HALF_EVEN')"),
        CheckConstraint("fee_basis IN ('ORIGINAL','REMAINING')"),
        CheckConstraint("cost_includes_fee IN (0,1)"),
        CheckConstraint("typeof(lot_selections_json)='text'"),
        Index("ledger_postings_account", "portfolio_id", "account_id", "transaction_id"),
        Index("ledger_postings_instrument", "portfolio_id", "instrument_code", "transaction_id"),
        Index("ledger_postings_lot_identity", "portfolio_id", "lot_id"),
        Index("ledger_one_posting_reversal", "reverses_posting_id", unique=True,
              sqlite_where=text("reverses_posting_id IS NOT NULL")),
    )

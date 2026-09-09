"""The two disposable projections; balances are aggregated from journal facts."""

from sqlalchemy import ForeignKeyConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, integer_check


class LotBalanceRow(Base):
    __tablename__ = "ledger_lot_balances"

    lot_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str]
    account_id: Mapped[str]
    instrument_code: Mapped[str]
    root_transaction_id: Mapped[str]
    opening_transaction_id: Mapped[str]
    opening_posting_id: Mapped[str]
    business_date: Mapped[str]
    occurred_order: Mapped[str]
    sequence: Mapped[int]
    ordering_key: Mapped[str]
    original_quantity: Mapped[int]
    original_amount_minor: Mapped[int]
    original_fee_minor: Mapped[int]
    remaining_quantity: Mapped[int]
    remaining_amount_minor: Mapped[int]
    remaining_fee_minor: Mapped[int]
    price_scaled: Mapped[int | None]
    price_scale: Mapped[int | None]
    rounding: Mapped[str]
    fee_rounding: Mapped[str]
    fee_basis: Mapped[str]
    cost_includes_fee: Mapped[int]

    __table_args__ = (
        ForeignKeyConstraint(["account_id", "portfolio_id"],
                             ["ledger_accounts.account_id", "ledger_accounts.portfolio_id"]),
        ForeignKeyConstraint(["opening_transaction_id", "root_transaction_id", "portfolio_id"],
                             ["ledger_journal_transactions.transaction_id",
                              "ledger_journal_transactions.root_transaction_id",
                              "ledger_journal_transactions.portfolio_id"]),
        ForeignKeyConstraint(["opening_posting_id", "opening_transaction_id"],
                             ["ledger_postings.posting_id", "ledger_postings.transaction_id"]),
        *(integer_check(column) for column in (
            "sequence", "original_quantity", "original_amount_minor",
            "remaining_quantity", "remaining_amount_minor",
        )),
        integer_check("original_fee_minor", minimum=0),
        integer_check("remaining_fee_minor", minimum=0),
        Index("ledger_lot_balances_order", "portfolio_id", "account_id", "instrument_code",
              "business_date", "occurred_order", "sequence", "ordering_key"),
    )


class ConsumptionRow(Base):
    __tablename__ = "ledger_consumptions"

    closing_posting_id: Mapped[str] = mapped_column(primary_key=True)
    ordinal: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str]
    closing_transaction_id: Mapped[str]
    closing_root_transaction_id: Mapped[str]
    opening_transaction_id: Mapped[str]
    opening_posting_id: Mapped[str]
    opening_root_transaction_id: Mapped[str]
    lot_id: Mapped[str]
    quantity: Mapped[int]
    open_amount_minor: Mapped[int]
    close_amount_minor: Mapped[int]
    open_fee_minor: Mapped[int]
    close_fee_minor: Mapped[int]

    __table_args__ = (
        *(ForeignKeyConstraint([f"{side}_transaction_id", f"{side}_root_transaction_id", "portfolio_id"],
                               ["ledger_journal_transactions.transaction_id",
                                "ledger_journal_transactions.root_transaction_id",
                                "ledger_journal_transactions.portfolio_id"])
          for side in ("opening", "closing")),
        *(ForeignKeyConstraint([f"{side}_posting_id", f"{side}_transaction_id"],
                               ["ledger_postings.posting_id", "ledger_postings.transaction_id"])
          for side in ("opening", "closing")),
        integer_check("ordinal", minimum=0),
        integer_check("quantity", minimum=1),
        integer_check("open_amount_minor"),
        integer_check("close_amount_minor"),
        integer_check("open_fee_minor", minimum=0),
        integer_check("close_fee_minor", minimum=0),
        Index("ledger_consumptions_closing", "portfolio_id", "closing_transaction_id"),
        Index("ledger_consumptions_lot", "portfolio_id", "lot_id"),
    )

"""Reservations, immutable receipts/audit and store lifecycle mappings."""

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, integer_check


class ReservationRow(Base):
    __tablename__ = "ledger_reservations"

    reservation_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str]
    account_id: Mapped[str]
    kind: Mapped[str]
    status: Mapped[str]
    source_namespace: Mapped[str]
    source_key: Mapped[str]
    input_digest: Mapped[str]
    amount_minor: Mapped[int | None]
    supplemental_availability_minor: Mapped[int]
    instrument_code: Mapped[str | None]
    quantity: Mapped[int | None]
    consumed_amount_minor: Mapped[int | None]
    consumed_quantity: Mapped[int | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]

    __table_args__ = (
        UniqueConstraint("portfolio_id", "source_namespace", "source_key"),
        UniqueConstraint("reservation_id", "portfolio_id"),
        ForeignKeyConstraint(["account_id", "portfolio_id"],
                             ["ledger_accounts.account_id", "ledger_accounts.portfolio_id"]),
        CheckConstraint("status IN ('ACTIVE','CONSUMED','RELEASED')"),
        CheckConstraint(
            "(kind='AMOUNT' AND amount_minor IS NOT NULL AND quantity IS NULL "
            "AND instrument_code IS NULL AND consumed_quantity IS NULL) OR "
            "(kind='QUANTITY' AND quantity IS NOT NULL AND amount_minor IS NULL "
            "AND instrument_code IS NOT NULL AND length(instrument_code)>0 "
            "AND consumed_amount_minor IS NULL AND supplemental_availability_minor=0)"
        ),
        CheckConstraint(
            "(status='CONSUMED' AND ((kind='AMOUNT' AND consumed_amount_minor IS NOT NULL) OR "
            "(kind='QUANTITY' AND consumed_quantity IS NOT NULL))) OR "
            "(status<>'CONSUMED' AND consumed_amount_minor IS NULL AND consumed_quantity IS NULL)"
        ),
        integer_check("amount_minor", nullable=True, minimum=1),
        integer_check("quantity", nullable=True, minimum=1),
        integer_check("supplemental_availability_minor", minimum=0),
        integer_check("consumed_amount_minor", nullable=True, minimum=0),
        integer_check("consumed_quantity", nullable=True, minimum=0),
        Index("ledger_reservations_active", "portfolio_id", "account_id", "status", "instrument_code"),
    )


class AuditRow(Base):
    __tablename__ = "ledger_audit_events"

    audit_id: Mapped[str] = mapped_column(primary_key=True)
    portfolio_id: Mapped[str | None] = mapped_column(ForeignKey("ledger_portfolios.portfolio_id"))
    action: Mapped[str]
    entity_kind: Mapped[str]
    entity_id: Mapped[str]
    command_namespace: Mapped[str | None]
    command_key: Mapped[str | None]
    reason: Mapped[str]
    payload_version: Mapped[int]
    payload_json: Mapped[str]
    payload_digest: Mapped[str]
    recorded_at: Mapped[str]

    __table_args__ = (
        UniqueConstraint("audit_id", "portfolio_id"),
        integer_check("payload_version", minimum=1),
        CheckConstraint("(command_namespace IS NULL) = (command_key IS NULL)"),
        CheckConstraint(
            "action<>'LEGACY_RECORD_IMPORTED' OR "
            "(command_namespace IS NOT NULL AND command_namespace='schema.migration' "
            "AND command_key IS NOT NULL AND length(command_key)>0)"
        ),
        Index("ledger_audit_entity", "portfolio_id", "entity_kind", "entity_id", "recorded_at"),
        Index("ledger_audit_command", "portfolio_id", "command_namespace", "command_key"),
        Index("ledger_legacy_identity", "command_namespace", "command_key", "entity_kind", "entity_id",
              unique=True, sqlite_where=text("action='LEGACY_RECORD_IMPORTED'")),
    )


class ReceiptRow(Base):
    __tablename__ = "ledger_command_receipts"

    portfolio_id: Mapped[str] = mapped_column(ForeignKey("ledger_portfolios.portfolio_id"), primary_key=True)
    command_namespace: Mapped[str] = mapped_column(primary_key=True)
    command_key: Mapped[str] = mapped_column(primary_key=True)
    status: Mapped[str]
    capability: Mapped[str]
    digest_version: Mapped[int]
    request_digest: Mapped[str]
    request_json: Mapped[str | None]
    result_version: Mapped[int | None]
    result_json: Mapped[str | None]
    legacy_audit_id: Mapped[str | None]
    recorded_at: Mapped[str]

    __table_args__ = (
        ForeignKeyConstraint(["legacy_audit_id", "portfolio_id"],
                             ["ledger_audit_events.audit_id", "ledger_audit_events.portfolio_id"]),
        integer_check("digest_version", minimum=1),
        integer_check("result_version", nullable=True, minimum=1),
        CheckConstraint(
            "(status='COMPLETED' AND request_json IS NOT NULL AND result_version IS NOT NULL "
            "AND result_json IS NOT NULL) OR (status='LEGACY_ONLY' AND legacy_audit_id IS NOT NULL)"
        ),
    )


SCHEMA_VERSION = 2
ENGINE_VERSION = "four-entity-replay-1"


def supports_versions(schema_version: int, engine_version: str) -> bool:
    return schema_version == SCHEMA_VERSION and engine_version == ENGINE_VERSION


class StoreStateRow(Base):
    __tablename__ = "ledger_store_state"

    singleton: Mapped[int] = mapped_column(primary_key=True)
    schema_version: Mapped[int]
    engine_version: Mapped[str]
    store_epoch: Mapped[str]
    installed_at: Mapped[str]

    __table_args__ = (
        CheckConstraint("singleton=1"),
        integer_check("schema_version", minimum=1),
    )

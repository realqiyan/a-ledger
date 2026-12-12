"""Permanent operation identity shared by journal and reservations."""

from dataclasses import asdict, dataclass
import json

from sqlalchemy import insert, select

from ...errors import CorruptHistory, IdempotencyConflict, LegacyCommandUnavailable
from ...serialization import digest_text, json_text
from ...journal.results import BatchResult, CreatedTransaction, ItemResult, PostingIdentity
from ...domain.journal import CommandKey, JournalBatch, SourceIdentity
from ...reservations.types import ReservationRecord
from .base import identity, now
from .control_models import AuditRow, ReceiptRow


@dataclass(frozen=True, slots=True)
class CommandRequest:
    """Bind lookup and completion to one encoded v1 request on the caller's connection."""

    portfolio_id: str
    command: CommandKey
    capability: str
    text: str
    digest: str

    @classmethod
    def journal(cls, batch: JournalBatch) -> "CommandRequest":
        actions = [{"action": type(item).__name__.upper(), **asdict(item)} for item in batch.actions]
        return cls._encode(batch.portfolio_id, batch.command, "journal", {"actions": actions})

    @classmethod
    def reservation(cls, portfolio_id, command, operation, **inputs) -> "CommandRequest":
        return cls._encode(portfolio_id, command, "reservations", {"operation": operation, **inputs})

    @classmethod
    def _encode(cls, portfolio_id, command, capability, fields):
        payload = {"format": 1, "portfolio_id": portfolio_id, "command": asdict(command), **fields}
        # Only reservation payloads include a capability field in format 1.
        if capability == "reservations":
            payload["capability"] = capability
        text = json_text(payload)
        return cls(portfolio_id, command, capability, text, digest_text(text))

    def find(self, connection):
        return find(connection, self.portfolio_id, self.command,
                    request_digest=self.digest, capability=self.capability)

    def save(self, connection, result) -> None:
        connection.execute(insert(ReceiptRow), dict(
            portfolio_id=self.portfolio_id, command_namespace=self.command.namespace, command_key=self.command.key,
            status="COMPLETED", capability=self.capability, digest_version=1, request_digest=self.digest,
            request_json=self.text, result_version=1, result_json=json_text(asdict(result)), recorded_at=now(),
        ))


def find(connection, portfolio_id, command, *, capability, request_digest=None):
    row = connection.execute(select(ReceiptRow.__table__).where(
        ReceiptRow.portfolio_id == portfolio_id, ReceiptRow.command_namespace == command.namespace,
        ReceiptRow.command_key == command.key,
    )).mappings().first()
    if row is None:
        return None
    if row["status"] == "LEGACY_ONLY":
        raise LegacyCommandUnavailable("command identity is reserved by a historical operation",
                                       legacy_audit_id=row["legacy_audit_id"])
    if ((request_digest is not None and row["request_digest"] != request_digest)
            or row["capability"] != capability):
        raise IdempotencyConflict("command key was already used for different inputs", command=command)
    if row["result_version"] != 1:
        raise CorruptHistory("unsupported stored command result format")
    return row


def read_batch_result(row) -> BatchResult:
    try:
        data = json.loads(row["result_json"])
        items = []
        for item in data["items"]:
            transactions = tuple(CreatedTransaction(
                entry["transaction_id"], entry["kind"], tuple(PostingIdentity(**value) for value in entry["postings"]),
            ) for entry in item["created_transactions"])
            items.append(ItemResult(item["item_key"], item["status"], item["root_transaction_id"],
                                    item["original_transaction_id"], transactions))
        return BatchResult(data["portfolio_id"], CommandKey(**data["command"]), tuple(items), replayed=True)
    except (ValueError, TypeError, KeyError) as exc:
        raise CorruptHistory("invalid stored journal receipt") from exc


def read_reservation_result(row) -> ReservationRecord:
    try:
        data = json.loads(row["result_json"])
        return ReservationRecord(**{**data, "source": SourceIdentity(**data["source"])})
    except (ValueError, TypeError, KeyError) as exc:
        raise CorruptHistory("invalid stored reservation receipt") from exc


def audit(connection, portfolio_id, action, entity_kind, entity_id, command, payload, reason=""):
    text = json_text(payload)
    connection.execute(insert(AuditRow), dict(
        audit_id=identity(), portfolio_id=portfolio_id, action=action, entity_kind=entity_kind,
        entity_id=entity_id, command_namespace=command.namespace, command_key=command.key, reason=reason,
        payload_version=1, payload_json=text, payload_digest=digest_text(text), recorded_at=now(),
    ))

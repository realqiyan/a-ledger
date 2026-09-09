"""Permanent operation identity shared by journal and reservations."""

from dataclasses import asdict, replace
import json

from sqlalchemy import insert, select

from ...errors import CorruptHistory, IdempotencyConflict, LegacyCommandUnavailable
from ...journal.normalization import digest, json_text
from ...journal.results import BatchResult, CreatedTransaction, ItemResult, PostingIdentity
from ...domain.journal import CommandKey
from .base import identity, now
from .control_models import AuditRow, ReceiptRow


def find(connection, portfolio_id, command, *, request_digest=None, capability=None):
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
            or (capability is not None and row["capability"] != capability)):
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


def save(connection, portfolio_id, command, capability, payload, result) -> None:
    connection.execute(insert(ReceiptRow), dict(
        portfolio_id=portfolio_id, command_namespace=command.namespace, command_key=command.key,
        status="COMPLETED", capability=capability, digest_version=1, request_digest=digest(payload),
        request_json=json_text(payload), result_version=1, result_json=json_text(result), recorded_at=now(),
    ))


def audit(connection, portfolio_id, action, entity_kind, entity_id, command, payload, reason=""):
    connection.execute(insert(AuditRow), dict(
        audit_id=identity(), portfolio_id=portfolio_id, action=action, entity_kind=entity_kind,
        entity_id=entity_id, command_namespace=command.namespace, command_key=command.key, reason=reason,
        payload_version=1, payload_json=json_text(payload), payload_digest=digest(payload), recorded_at=now(),
    ))

"""Read audit payloads and match retained accounting history to its approvals."""
import json

from sqlalchemy import select

from ...errors import CorruptHistory
from ...serialization import digest
from .control_models import AuditRow
from .core_models import TransactionRow


def read_payload(row):
    if row["payload_version"] != 1:
        raise CorruptHistory("unsupported audit payload format")
    try:
        payload = json.loads(row["payload_json"])
        if not isinstance(payload, dict):
            raise ValueError("audit details must be an object")
        # V1 hashes canonical JSON, independent of archive formatting.
        if digest(payload) != row["payload_digest"]:
            raise ValueError("audit payload digest differs")
        if row["action"] == "SDK_MIGRATED" and (
            type(payload.get("format")) is not int or payload["format"] != 1
            or not isinstance(payload.get("manifest"), dict)
        ):
            raise ValueError("archive payload format differs")
        return payload
    except (ValueError, TypeError) as exc:
        raise CorruptHistory("invalid stored audit payload") from exc


def _retention_approvals(connection):
    approvals = {}
    statement = select(AuditRow.action, AuditRow.payload_version, AuditRow.payload_json, AuditRow.payload_digest)
    for row in connection.execute(statement).mappings():
        payload = read_payload(row)
        if row["action"] != "SDK_MIGRATED":
            continue
        entries = payload["manifest"].get("retained_history_gaps", [])
        if not isinstance(entries, list):
            raise CorruptHistory("invalid historical retention list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise CorruptHistory("invalid historical retention entry")
            identity, reason = entry.get("transaction_id"), entry.get("reason")
            if not isinstance(identity, str) or not identity or not isinstance(reason, str) or not reason:
                raise CorruptHistory("missing historical retention identity or reason")
            if identity in approvals:
                raise CorruptHistory("duplicate historical retention approval")
            approvals[identity] = reason
    return approvals


def validate_retained_history(connection):
    # Either side may be empty in a damaged image. Always compare both inventories.
    approvals = _retention_approvals(connection)
    table = TransactionRow.__table__.c
    rows = connection.execute(select(
        table.transaction_id, table.root_transaction_id, table.kind,
        table.reverses_transaction_id, table.history_note,
    ).where(table.history_note != "")).all()
    roots = {row.transaction_id for row in rows if row.kind == "POSTED"}
    if roots != approvals.keys():
        raise CorruptHistory("annotated history differs from explicit historical approvals")
    for row in rows:
        original = row.transaction_id if row.kind == "POSTED" else row.reverses_transaction_id
        if original not in roots or row.history_note != approvals[original] or row.root_transaction_id != original:
            raise CorruptHistory("historical retention note or root changed")

"""Annotated immutable history must match explicit retained audit evidence."""

from sqlalchemy import select

from ...errors import CorruptHistory
from .audit_evidence import verified_payload
from .control_models import AuditRow
from .core_models import TransactionRow


def validate_retained_history(connection):
    table = TransactionRow.__table__
    rows = connection.execute(select(table).where(table.c.history_note != "")).mappings().all()
    if not rows:
        return
    approvals = {}
    for row in connection.execute(select(AuditRow.__table__).where(AuditRow.action == "SDK_MIGRATED")).mappings():
        payload = verified_payload(row)
        for approval in payload["manifest"].get("retained_history_gaps", ()):
            identity = approval["transaction_id"]
            if identity in approvals:
                raise CorruptHistory("duplicate historical retention approval")
            approvals[identity] = approval
    roots = {row["transaction_id"]: row for row in rows if row["kind"] == "POSTED"}
    if set(roots) != set(approvals):
        raise CorruptHistory("annotated history differs from explicit historical approvals")
    for row in rows:
        original_id = row["transaction_id"] if row["kind"] == "POSTED" else row["reverses_transaction_id"]
        if (original_id not in roots or row["history_note"] != approvals[original_id]["reason"]
                or row["root_transaction_id"] != original_id):
            raise CorruptHistory("historical retention note or root changed")

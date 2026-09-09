"""Batch reservation/audit filters without coupling to business tables."""

from sqlalchemy import func, select, tuple_
import json

from ...errors import CorruptHistory

from ...journal.normalization import json_text
from ...queries.contracts import AuditEvent
from ...queries.results import BatchLookup, Page
from .control_models import AuditRow, ReservationRow
from .query_expressions import membership, page_bounds
from .reservation_read import read_reservation


def list_reservations(connection, portfolio_id, *, reservation_ids=None, account_ids=None, statuses=None,
                      instrument_codes=None, limit=100, offset=0):
    page_bounds(limit, offset)
    statement = select(ReservationRow.__table__).where(ReservationRow.portfolio_id == portfolio_id)
    for column, values in ((ReservationRow.reservation_id, reservation_ids), (ReservationRow.account_id, account_ids),
                           (ReservationRow.status, statuses), (ReservationRow.instrument_code, instrument_codes)):
        if values is not None:
            statement = statement.where(membership(column, values))
    total = connection.scalar(select(func.count()).select_from(statement.subquery()))
    rows = connection.execute(statement.order_by(ReservationRow.created_at, ReservationRow.reservation_id).limit(limit).offset(offset)).mappings()
    return Page(tuple(read_reservation(row) for row in rows), total, limit, offset)


def find_reservation_sources(connection, portfolio_id, sources):
    sources = tuple(dict.fromkeys(sources))
    members = func.json_each(json_text([(item.namespace, item.key) for item in sources])).table_valued("value")
    pairs = select(func.json_extract(members.c.value, "$[0]"), func.json_extract(members.c.value, "$[1]"))
    rows = connection.execute(select(ReservationRow.__table__).where(
        ReservationRow.portfolio_id == portfolio_id,
        tuple_(ReservationRow.source_namespace, ReservationRow.source_key).in_(pairs),
    )).mappings()
    records = tuple(read_reservation(row) for row in rows)
    found = {record.source: record for record in records}
    return BatchLookup(found, tuple(source for source in sources if source not in found))


def list_audit(connection, portfolio_id, *, entity_kind=None, entity_ids=None, command=None, include_imported=False,
               limit=100, offset=0):
    page_bounds(limit, offset)
    statement = select(AuditRow.__table__).where(AuditRow.portfolio_id == portfolio_id)
    if not include_imported:
        statement = statement.where(AuditRow.action != "LEGACY_RECORD_IMPORTED")
    if entity_kind is not None:
        statement = statement.where(AuditRow.entity_kind == entity_kind)
    if entity_ids is not None:
        statement = statement.where(membership(AuditRow.entity_id, entity_ids))
    if command is not None:
        statement = statement.where(AuditRow.command_namespace == command.namespace, AuditRow.command_key == command.key)
    total = connection.scalar(select(func.count()).select_from(statement.subquery()))
    rows = connection.execute(statement.order_by(AuditRow.recorded_at.desc(), AuditRow.audit_id.desc()).limit(limit).offset(offset)).mappings()
    result = []
    for row in rows:
        if row["payload_version"] != 1:
            raise CorruptHistory("unsupported audit payload format")
        try:
            details = json.loads(row["payload_json"])
            if not isinstance(details, dict):
                raise ValueError("audit details must be an object")
            fields = {name: row[name] for name in AuditEvent.__dataclass_fields__ if name != "details"}
            result.append(AuditEvent(**fields, details=details))
        except (ValueError, TypeError) as exc:
            raise CorruptHistory("invalid stored audit payload") from exc
    return Page(tuple(result), total, limit, offset)

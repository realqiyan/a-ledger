"""Fresh schema installation and read-only validation, never an implicit upgrade."""

from dataclasses import dataclass
from itertools import groupby
import re

from sqlalchemy import CheckConstraint, UniqueConstraint, inspect as sa_inspect, select
from sqlalchemy.engine import Connection

from ...errors import SchemaMismatch
from ..transaction import operation
from .base import Base, identity, now
from .control_models import ENGINE_VERSION, SCHEMA_VERSION, StoreStateRow, supports_versions
from .core_models import AccountRow, PortfolioRow, PostingRow, TransactionRow
from .history_validation import rebuild, validate_full
from .projection_models import ConsumptionRow, LotBalanceRow
from .triggers import TRIGGERS


# Explicit imports register the complete inventory without dynamic module scans.
CORE_MODELS = (PortfolioRow, AccountRow, TransactionRow, PostingRow)
PROJECTION_MODELS = (LotBalanceRow, ConsumptionRow)
OWNED_TABLES = frozenset(Base.metadata.tables)


_QUOTED = re.compile(r"""('(?:''|[^'])*'|"(?:""|[^"])*")""")


def normalized(sql) -> tuple[str, ...]:
    """Ignore layout whitespace without rewriting quoted values or names."""
    return tuple(
        part if index % 2 else " ".join(part.split())
        for index, part in enumerate(_QUOTED.split(str(sql)))
    )


@dataclass(frozen=True, slots=True)
class SchemaInspection:
    tables: tuple[str, ...]
    schema_version: int | None
    engine_version: str | None
    store_epoch: str | None
    problems: tuple[str, ...]


def _foreign_keys(connection, table_name):
    """Read effective SQLite actions, including MATCH and multiline declarations."""
    rows = connection.exec_driver_sql(
        'SELECT id, "table" AS parent, "from" AS child_column, '
        '"to" AS parent_column, on_update, on_delete '
        'FROM pragma_foreign_key_list(?) ORDER BY id, seq', (table_name,),
    )
    for _, group in groupby(rows, key=lambda row: row.id):
        parts = tuple(group)
        target = parts[0].parent
        columns = tuple(part.parent_column for part in parts)
        if columns[0] is None and target in OWNED_TABLES:
            # REFERENCES parent without named columns uses its primary key.
            columns = tuple(Base.metadata.tables[target].primary_key.columns.keys())
        yield (tuple(part.child_column for part in parts),
               tuple(f"{target}.{column}" for column in columns),
               parts[0].on_update, parts[0].on_delete)


def _table_problems(inspector, table, ddl):
    name = table.name
    columns = {item["name"]: item for item in inspector.get_columns(name)}
    if set(columns) != set(table.columns.keys()):
        yield f"{name}: column inventory differs"
        return
    for column in table.columns:
        actual = columns[column.name]
        if (actual["type"].compile(dialect=ddl.dialect) != column.type.compile(dialect=ddl.dialect)
                or actual["nullable"] != column.nullable):
            yield f"{name}.{column.name}: type or nullability differs"
        if actual.get("default") != ddl.get_column_default_string(column):
            yield f"{name}.{column.name}: column default differs"

    primary = tuple(column.name for column in table.primary_key.columns)
    if tuple(inspector.get_pk_constraint(name)["constrained_columns"]) != primary:
        yield f"{name}: primary key differs"
    indexes = {item["name"]: item for item in inspector.get_indexes(name)}
    for index in sorted(table.indexes, key=lambda item: item.name):
        actual = indexes.get(index.name)
        if (actual is None or bool(actual["unique"]) != index.unique
                or tuple(actual["column_names"]) != tuple(column.name for column in index.columns)
                or normalized(actual.get("dialect_options", {}).get("sqlite_where"))
                != normalized(index.dialect_options["sqlite"].get("where"))):
            yield f"{name}: index {index.name} differs"

    expected_unique = {tuple(column.name for column in constraint.columns)
                       for constraint in table.constraints if isinstance(constraint, UniqueConstraint)}
    actual_unique = {tuple(item["column_names"]) for item in inspector.get_unique_constraints(name)}
    if expected_unique != actual_unique:
        yield f"{name}: unique constraints differ"
    expected_fks = {
        (tuple(fk.parent.name for fk in constraint.elements),
         tuple(fk.target_fullname for fk in constraint.elements),
         constraint.onupdate or "NO ACTION", constraint.ondelete or "NO ACTION")
        for constraint in table.foreign_key_constraints
    }
    actual_fks = set(_foreign_keys(inspector.bind, name))
    if expected_fks != actual_fks:
        yield f"{name}: foreign keys differ"
    expected_checks = {normalized(constraint.sqltext) for constraint in table.constraints
                       if isinstance(constraint, CheckConstraint)}
    actual_checks = {normalized(item["sqltext"]) for item in inspector.get_check_constraints(name)}
    if expected_checks != actual_checks:
        yield f"{name}: check constraints differ"


def inspect(connection: Connection) -> SchemaInspection:
    """Inspect only. Unknown/incomplete SDK layouts are reported, not repaired."""
    inspector = sa_inspect(connection)
    # a-options already owns ledger_audit_log and ledger_command_operations.
    # Ownership is explicit, not inferred from a name prefix.
    names = tuple(sorted(set(inspector.get_table_names()) & OWNED_TABLES))
    problems = []
    missing = OWNED_TABLES.difference(names)
    if missing:
        problems.append(f"SDK table inventory differs: missing={sorted(missing)}, extra=[]")
    ddl = connection.dialect.ddl_compiler(connection.dialect, None)
    for name in names:
        problems.extend(_table_problems(inspector, Base.metadata.tables[name], ddl))
    present_triggers = dict(connection.exec_driver_sql(
        "SELECT name,sql FROM sqlite_master WHERE type='trigger'"
    ).all())
    for name, statement in TRIGGERS.items():
        if normalized(present_triggers.get(name)) != normalized(statement):
            problems.append(f"invariant trigger {name} missing or altered")
    version = engine_version = epoch = None
    if "ledger_store_state" in names:
        columns = {column["name"] for column in inspector.get_columns("ledger_store_state")}
        if set(StoreStateRow.__table__.columns.keys()) <= columns:
            states = connection.execute(select(StoreStateRow.__table__)).mappings().all()
            if len(states) != 1 or states[0]["singleton"] != 1:
                problems.append("store state must have exactly one singleton row")
            else:
                state = states[0]
                version, engine_version, epoch = state["schema_version"], state["engine_version"], state["store_epoch"]
                if not supports_versions(version, engine_version) or not epoch:
                    problems.append("unsupported store or engine contract")
    return SchemaInspection(names, version, engine_version, epoch, tuple(problems))


def validate(connection: Connection, *, depth: str = "STRUCTURAL") -> SchemaInspection:
    if depth not in {"STRUCTURAL", "FULL"}:
        raise ValueError("validation depth must be STRUCTURAL or FULL")
    result = inspect(connection)
    if result.problems:
        raise SchemaMismatch("ledger schema is incomplete or unsupported", problems=result.problems)
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise SchemaMismatch("database contains foreign-key violations")
    if connection.exec_driver_sql("PRAGMA integrity_check").scalars().all() != ["ok"]:
        raise SchemaMismatch("database integrity check failed")
    if depth == "FULL":
        validate_full(connection)
    return result


def install(connection: Connection) -> SchemaInspection:
    """Install into an empty SDK namespace inside the caller's transaction.

    Existing application tables and user_version are left to their owner. A
    partial or unsupported ledger is rejected.
    """
    with operation(connection) as session:
        existing = set(sa_inspect(connection).get_table_names()) & OWNED_TABLES
        if existing:
            return validate(connection)
        Base.metadata.create_all(connection)
        for statement in TRIGGERS.values():
            connection.exec_driver_sql(statement)
        session.add(StoreStateRow(
            singleton=1, schema_version=SCHEMA_VERSION, engine_version=ENGINE_VERSION,
            store_epoch=identity(), installed_at=now(),
        ))
        session.flush()
        return validate(connection)


def renew_store_epoch(connection: Connection) -> str:
    """Invalidate previews after a caller-validated restore.

    Fetch state on every invocation: restore may replace the database image while
    retaining the same SQLAlchemy Connection. No process-level state cache is used.
    """
    with operation(connection) as session:
        validate(connection)
        state = session.get(StoreStateRow, 1)
        state.store_epoch = identity()
        return state.store_epoch


def rebuild_projection(connection: Connection, portfolio_ids) -> None:
    """Explicit maintenance on a caller-owned transaction, preserving all facts."""
    with operation(connection):
        validate(connection)
        rebuild(connection, portfolio_ids)

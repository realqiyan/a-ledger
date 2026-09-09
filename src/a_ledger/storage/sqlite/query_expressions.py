"""SQLite query mechanics: bounded parameters and explicit effective facts."""

from sqlalchemy import func, select

from ...errors import InvalidInput
from ...journal.normalization import json_text
from ...validation import identifier, integer
from .core_models import TransactionRow


def membership(column, values):
    if isinstance(values, (str, bytes)):
        raise InvalidInput("query identity filters require a collection, not a single string")
    identities = tuple(dict.fromkeys(values))
    for value in identities:
        identifier(value, "query identity")
    # SQLite JSON table-valued membership uses one parameter even for 10k IDs.
    # Values remain bound data and cannot name a table or inject SQL.
    members = func.json_each(json_text(identities)).table_valued("value")
    return column.in_(select(members.c.value))


def scoped(column, identities):
    identities = tuple(identities)
    if len(identities) == 1:
        # Equality lets SQLite use the portfolio/economic-order index without
        # treating an ordinary single-portfolio page as a multi-scope sort.
        identifier(identities[0], "portfolio identity")
        return column == identities[0]
    return membership(column, identities)


def effective(table=None):
    table = TransactionRow.__table__ if table is None else table
    reversal = TransactionRow.__table__.alias("reversal")
    return (table.c.kind == "POSTED") & ~select(reversal.c.transaction_id).where(
        reversal.c.reverses_transaction_id == table.c.transaction_id,
    ).exists()


def last_posted(table=None):
    table = TransactionRow.__table__ if table is None else table
    replacement = TransactionRow.__table__.alias("replacement")
    return (table.c.kind == "POSTED") & ~select(replacement.c.transaction_id).where(
        replacement.c.replaces_transaction_id == table.c.transaction_id,
    ).exists()


def page_bounds(limit, offset):
    integer(limit, "page limit", minimum=1)
    integer(offset, "page offset", minimum=0)
    if limit > 1000:
        raise InvalidInput("page limit must not exceed 1000")

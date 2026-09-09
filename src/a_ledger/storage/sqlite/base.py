"""Shared SQLAlchemy mapping conventions; accounting rules live in the domain."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


def integer_check(column: str, *, nullable: bool = False, minimum: int = -(2**63 - 1)):
    condition = (
        f"typeof({column})='integer' AND "
        f"{column} BETWEEN {minimum} AND {2**63 - 1}"
    )
    if nullable:
        condition = f"{column} IS NULL OR ({condition})"
    return CheckConstraint(condition, name=f"ck_{column}_integer")


def now() -> str:
    return datetime.now(UTC).isoformat()


def identity() -> str:
    return str(uuid4())

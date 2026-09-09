"""Pure input and integer boundaries shared by accounting capabilities."""

from datetime import UTC, date, datetime

from .errors import InvalidInput, NumericRangeError


def integer(value: int, name: str, *, minimum: int = -(2**63 - 1)) -> int:
    if type(value) is not int:
        raise InvalidInput(f"{name} must be an integer", field=name)
    if not minimum <= value <= 2**63 - 1:
        raise NumericRangeError(f"{name} is outside the supported integer range", field=name)
    return value


def identifier(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput(f"{name} must be nonempty text", field=name)
    return value


def immutable_sequence(value, name: str) -> tuple:
    try:
        return tuple(value)
    except TypeError as exc:
        raise InvalidInput(f"{name} must be a sequence", field=name) from exc


def calendar_date(value: str) -> str:
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise InvalidInput("business_date must be an ISO calendar date") from exc
    return value


def occurrence(value: str) -> datetime:
    try:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidInput("occurred_at must be an ISO datetime") from exc


def occurrence_order(value: str) -> str:
    instant = occurrence(value)
    if instant.tzinfo is not None:
        instant = instant.astimezone(UTC).replace(tzinfo=None)
    return instant.isoformat(timespec="microseconds")

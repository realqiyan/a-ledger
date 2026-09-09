"""Detach nested audit values from mutable storage/serialization objects."""

from collections.abc import Mapping
from types import MappingProxyType


def freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(item) for item in value)
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError("audit values must contain accounting scalars, mappings or sequences")

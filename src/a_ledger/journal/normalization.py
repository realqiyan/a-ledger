"""Canonical command identity, independent of storage and generated IDs."""

from dataclasses import asdict
from hashlib import sha256
import json

from ..domain.journal import JournalBatch


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return sha256(json_text(value).encode()).hexdigest()


def batch_payload(batch: JournalBatch) -> dict:
    return {
        "format": 1, "portfolio_id": batch.portfolio_id, "command": asdict(batch.command),
        "actions": [{"action": type(item).__name__.upper(), **asdict(item)} for item in batch.actions],
    }

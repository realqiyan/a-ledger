"""Canonical UTF-8 representation shared by accounting identities and storage evidence."""

from hashlib import sha256
import json


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def digest(value) -> str:
    return digest_text(json_text(value))

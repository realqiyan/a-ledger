"""Verify immutable archived audit payloads used by history validation."""
import json
from ...errors import CorruptHistory
from ...journal.normalization import digest


def verified_payload(row):
    try:
        payload = json.loads(row["payload_json"])
        if (row["payload_version"] != 1 or payload["format"] != 1
                or digest(payload) != row["payload_digest"]):
            raise ValueError("archive payload digest or format differs")
        return payload
    except (ValueError, KeyError, TypeError) as exc:
        raise CorruptHistory("invalid archived audit evidence") from exc

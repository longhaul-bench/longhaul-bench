from __future__ import annotations

from datetime import datetime, timezone


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def gauge_record(turn: int, raw_capture: str, source: str = "cli_status") -> dict:
    return {
        "captured_at": iso_now(),
        "raw_capture": raw_capture,
        "source": source,
        "turn": turn,
    }

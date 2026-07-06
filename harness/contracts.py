from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except Exception:  # pragma: no cover - PyYAML is expected in normal harness runs.
    yaml = None


@dataclass(frozen=True)
class DriveContract:
    path: Path
    raw: dict[str, Any]
    digest: str

    @property
    def name(self) -> str:
        return str(self.raw.get("name", "unknown"))

    @property
    def kind(self) -> str:
        return str(self.raw.get("kind", "unknown"))

    @property
    def model(self) -> str:
        return str(self.raw.get("model", "unknown"))

    @property
    def drive(self) -> dict[str, Any]:
        value = self.raw.get("drive", {})
        return value if isinstance(value, dict) else {}

    @property
    def gauge(self) -> dict[str, Any]:
        value = self.raw.get("gauge", {})
        return value if isinstance(value, dict) else {}

    @property
    def gauge_billing(self) -> str:
        return str(self.gauge.get("billing", "api"))

    @property
    def gauge_source(self) -> str:
        return str(self.gauge.get("source", "cli_status"))

    @property
    def gauge_command(self) -> list[str] | None:
        command = self.gauge.get("capture_command")
        if isinstance(command, list):
            return [str(part) for part in command]
        if isinstance(command, str) and command and "pilot: TBD" not in command:
            return command.split()
        return None


def _fallback_parse_simple_yaml(text: str) -> dict[str, Any]:
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value == "":
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = value
    return root


def load_contract(path: Path) -> DriveContract:
    resolved = path.resolve()
    text = resolved.read_text(encoding="utf-8")
    if yaml is not None:
        raw = yaml.safe_load(text) or {}
    else:
        raw = _fallback_parse_simple_yaml(text)
    if not isinstance(raw, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return DriveContract(path=resolved, raw=raw, digest=digest)

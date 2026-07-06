from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from harness.adapters.base import AdapterError, AdapterTimeout, GaugeCaptureMixin, TurnResult
from harness.contracts import DriveContract


class CodexCliAdapter(GaugeCaptureMixin):
    def __init__(self, contract: DriveContract, *, turn_timeout: float) -> None:
        self.contract = contract
        self.turn_timeout = turn_timeout
        self.workdir: Path | None = None
        self.gauge_command = contract.gauge_command

    def start(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def command_for_turn(self, turn: int) -> list[str]:
        if turn <= 1:
            return ["codex", "exec", "--json"]
        return ["codex", "exec", "resume", "--last", "--json"]

    def dry_run_lines(self) -> list[str]:
        return [
            "turn 1 stdin -> " + " ".join(self.command_for_turn(1)),
            "turn 2+ stdin -> " + " ".join(self.command_for_turn(2)),
        ]

    def send_turn(self, turn: int, prompt: str) -> TurnResult:
        try:
            completed = subprocess.run(
                self.command_for_turn(turn),
                cwd=self.workdir,
                input=prompt,
                capture_output=True,
                encoding="utf-8",
                shell=False,
                timeout=self.turn_timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdapterTimeout(f"codex turn {turn} timed out") from exc
        if completed.returncode != 0:
            raise AdapterError((completed.stderr or completed.stdout or "").strip())
        return _parse_event_stream(completed.stdout)


def _parse_event_stream(stdout: str) -> TurnResult:
    final_text = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    events: list[str] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        text = _extract_text(event)
        if text:
            final_text = text
        usage = event.get("usage") if isinstance(event, dict) else None
        if isinstance(usage, dict):
            input_tokens = _int_from_usage(usage, "input_tokens", "prompt_tokens") or input_tokens
            output_tokens = _int_from_usage(usage, "output_tokens", "completion_tokens") or output_tokens
        if str(event.get("type", "")).casefold().find("compact") >= 0:
            events.append("compaction_observed")
    return TurnResult(
        response_text=final_text,
        provider_input_tokens=input_tokens,
        provider_output_tokens=output_tokens,
        events=events,
    )


def _extract_text(event: dict[str, Any]) -> str:
    for key in ("message", "content", "text", "final_response"):
        value = event.get(key)
        if isinstance(value, str):
            return value
    if event.get("type") in {"assistant_message", "final"}:
        value = event.get("data")
        if isinstance(value, dict):
            for key in ("message", "content", "text"):
                inner = value.get(key)
                if isinstance(inner, str):
                    return inner
    return ""


def _int_from_usage(usage: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int):
            return value
    return None

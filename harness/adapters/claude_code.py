from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from harness.adapters.base import AdapterError, AdapterTimeout, GaugeCaptureMixin, TurnResult
from harness.contracts import DriveContract


class ClaudeCodeAdapter(GaugeCaptureMixin):
    def __init__(self, contract: DriveContract, *, turn_timeout: float) -> None:
        self.contract = contract
        self.turn_timeout = turn_timeout
        self.workdir: Path | None = None
        self.gauge_command = contract.gauge_command
        self._started = False

    def start(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def command_for_turn(self, turn: int) -> list[str]:
        if turn <= 1:
            return ["claude", "-p", "--output-format", "json"]
        return ["claude", "-p", "--continue", "--output-format", "json"]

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
            raise AdapterTimeout(f"claude turn {turn} timed out") from exc
        if completed.returncode != 0:
            raise AdapterError((completed.stderr or completed.stdout or "").strip())
        return _parse_claude_json(completed.stdout)


def _parse_claude_json(stdout: str) -> TurnResult:
    try:
        data = json.loads(stdout or "{}")
    except json.JSONDecodeError as exc:
        raise AdapterError(f"claude output is not JSON: {stdout[:200]!r}") from exc
    response = data.get("result") or data.get("response") or data.get("content") or ""
    usage = data.get("usage", {})
    input_tokens = _int_from_usage(usage, "input_tokens", "prompt_tokens")
    return TurnResult(
        response_text=response if isinstance(response, str) else str(response),
        provider_input_tokens=input_tokens,
        provider_output_tokens=_int_from_usage(usage, "output_tokens", "completion_tokens"),
        provider_context_tokens=input_tokens,
        events=[],
    )


def _int_from_usage(usage: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = usage.get(key)
        if isinstance(value, int):
            return value
    return None

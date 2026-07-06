from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from harness.adapters.base import (
    AdapterError,
    AdapterTimeout,
    ContextExhaustion,
    GaugeCaptureMixin,
    TurnResult,
)
from harness.contracts import DriveContract


CODEX_COMPACT_LIMIT = "model_auto_compact_token_limit=218000"


class CodexCliAdapter(GaugeCaptureMixin):
    def __init__(self, contract: DriveContract, *, turn_timeout: float) -> None:
        self.contract = contract
        self.turn_timeout = turn_timeout
        self.workdir: Path | None = None
        self.gauge_command = contract.gauge_command
        self._exe: str | None = None
        self._cum_input = 0
        self._cum_output = 0

    def start(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def command_for_turn(self, turn: int) -> list[str]:
        # --skip-git-repo-check: codex exec refuses to run in a non-git,
        # untrusted workdir; the flag is the documented headless escape hatch.
        if turn <= 1:
            return ["codex", "exec", "--json", "--skip-git-repo-check", "-c", CODEX_COMPACT_LIMIT]
        return ["codex", "exec", "resume", "--last", "--json", "--skip-git-repo-check", "-c", CODEX_COMPACT_LIMIT]

    def _resolve_exe(self) -> str:
        # npm installs codex as a .cmd shim on Windows; CreateProcess only
        # resolves .exe for a bare name, so spawn the which()-resolved path.
        if self._exe is None:
            exe = shutil.which("codex")
            if exe is None:
                raise AdapterError("codex CLI not found on PATH")
            self._exe = exe
        return self._exe

    def dry_run_lines(self) -> list[str]:
        return [
            "turn 1 stdin -> " + " ".join(self.command_for_turn(1)),
            "turn 2+ stdin -> " + " ".join(self.command_for_turn(2)),
        ]

    def send_turn(self, turn: int, prompt: str) -> TurnResult:
        command = self.command_for_turn(turn)
        command[0] = self._resolve_exe()
        try:
            completed = subprocess.run(
                command,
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
            blob = ((completed.stdout or "") + (completed.stderr or "")).strip()
            # Verified live on 0.142.5: headless exec does NOT auto-compact;
            # it hard-fails with this message at the window edge (~272k input).
            if "context window" in blob.casefold():
                raise ContextExhaustion(blob[-300:])
            raise AdapterError(blob)
        return self._difference_usage(_parse_event_stream(completed.stdout))

    def _difference_usage(self, result: TurnResult) -> TurnResult:
        # codex turn.completed usage is thread-cumulative (verified live on
        # 0.142.5: t1=11075, t2=22183 = t1 + one request); the ledger wants
        # per-turn tokens, so difference against the previous cumulative.
        # A value smaller than the previous one means a fresh thread.
        if result.provider_input_tokens is not None:
            cum = result.provider_input_tokens
            prev = self._cum_input if cum >= self._cum_input else 0
            result.provider_input_tokens = cum - prev
            # Context size for a full-replay agent IS the per-request input;
            # storing the cumulative here would blind _infer_compaction
            # (growth would always dwarf expected growth).
            result.provider_context_tokens = cum - prev
            self._cum_input = cum
        if result.provider_output_tokens is not None:
            cum = result.provider_output_tokens
            prev = self._cum_output if cum >= self._cum_output else 0
            result.provider_output_tokens = cum - prev
            self._cum_output = cum
        return result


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
        item = event.get("item") if isinstance(event, dict) else None
        item_type = str(item.get("type", "")) if isinstance(item, dict) else ""
        if "compact" in str(event.get("type", "")).casefold() or "compact" in item_type.casefold():
            events.append("compaction_observed")
    return TurnResult(
        response_text=final_text,
        provider_input_tokens=input_tokens,
        provider_output_tokens=output_tokens,
        provider_context_tokens=input_tokens,
        events=events,
    )


def _extract_text(event: dict[str, Any]) -> str:
    # codex-cli >= 0.142 emits {"type": "item.completed",
    # "item": {"type": "agent_message", "text": ...}} for assistant output.
    if event.get("type") == "item.completed":
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") == "agent_message":
            value = item.get("text")
            if isinstance(value, str):
                return value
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

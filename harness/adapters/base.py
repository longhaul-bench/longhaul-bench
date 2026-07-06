from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


HARNESS_EVENTS = {
    "compaction_inferred",
    "compaction_observed",
    "retry",
    "rate_limit_stall",
    "session_restart",
    "format_violation",
    "timeout",
}

LEDGER_EVENTS = {
    "compaction_inferred",
    "compaction_observed",
    "retry",
    "rate_limit_stall",
    "session_restart",
    "format_violation",
}


@dataclass
class TurnResult:
    response_text: str
    provider_input_tokens: int | None
    provider_output_tokens: int | None
    provider_context_tokens: int | None = None
    events: list[str] = field(default_factory=list)
    # Full input the adapter actually delivered to the model, when the harness
    # composes the request itself (api_direct). None for CLI agents, whose
    # internal context assembly is invisible — there the turn prompt is the
    # only estimable input and the provider layer is authoritative.
    delivered_input_text: str | None = None


class AdapterError(Exception):
    """Base class for adapter failures."""


class ContextExhaustion(AdapterError):
    """The agent or provider hit its context limit; this is a DNF datapoint."""


class AdapterTimeout(AdapterError):
    """The turn exceeded the harness timeout."""


class Adapter(Protocol):
    def start(self, workdir: Path) -> None: ...

    def send_turn(self, turn: int, prompt: str) -> TurnResult: ...

    def capture_gauge(self) -> str | None: ...

    def close(self) -> None: ...


class GaugeCaptureMixin:
    gauge_command: list[str] | None
    workdir: Path | None

    def capture_gauge(self) -> str | None:
        if not self.gauge_command:
            return None
        completed = subprocess.run(
            self.gauge_command,
            cwd=self.workdir,
            input="",
            capture_output=True,
            encoding="utf-8",
            shell=False,
            timeout=30,
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        return output.rstrip("\n")

    def close(self) -> None:
        return None

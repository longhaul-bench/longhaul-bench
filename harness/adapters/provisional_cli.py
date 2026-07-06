from __future__ import annotations

from pathlib import Path

from harness.adapters.base import AdapterError, GaugeCaptureMixin, TurnResult
from harness.contracts import DriveContract


class ProvisionalCliAdapter(GaugeCaptureMixin):
    """Dry-run skeleton for provisional or externally-driven agents."""

    def __init__(self, contract: DriveContract, *, turn_timeout: float) -> None:
        self.contract = contract
        self.turn_timeout = turn_timeout
        self.workdir: Path | None = None
        self.gauge_command = contract.gauge_command

    def start(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def command_for_turn(self, turn: int) -> str:
        drive = self.contract.drive
        key = "start" if turn <= 1 else "turn"
        return str(drive.get(key) or f"{self.contract.name} <prompt>")

    def dry_run_lines(self) -> list[str]:
        if self.contract.kind == "external_runner":
            return [
                "external_runner=true",
                f"runner={self.contract.drive.get('runner', 'unspecified')}",
                "public_harness_drive=not_applicable",
            ]
        return [
            "provisional=true",
            "launchability=not_verified",
            f"turn 1 stdin -> {self.command_for_turn(1)}",
            f"turn 2+ stdin -> {self.command_for_turn(2)}",
        ]

    def send_turn(self, turn: int, prompt: str) -> TurnResult:
        if self.contract.kind == "external_runner":
            raise AdapterError(
                f"{self.contract.name} is driven by an external runner; score its emitted artifacts with scorer.score"
            )
        raise AdapterError(
            f"{self.contract.name} is provisional: GPT-5.5 launchability must be verified before official runs"
        )

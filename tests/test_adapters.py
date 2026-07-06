from __future__ import annotations

from pathlib import Path

from generator.longhaul_gen import write_artifacts
from harness.run import run_harness
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, read_jsonl


def test_timeout_then_retry_records_events_and_continues(tmp_path: Path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider(hang_requests={1}, hang_seconds=0.6) as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        meta = run_harness(
            run_dir=run_dir,
            contract_path=contract,
            out_dir=out_dir,
            max_turns=2,
            turn_timeout=0.1,
        )

    transcript = read_jsonl(out_dir / "transcript.jsonl")
    ledger = read_jsonl(out_dir / "ledger.jsonl")
    assert meta["dnf"] is False
    assert transcript[0]["events"] == ["timeout", "retry"]
    assert ledger[0]["events"] == ["retry"]
    assert provider.request_count >= 3


def test_two_consecutive_timeouts_mark_dnf(tmp_path: Path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider(hang_requests={1, 2}, hang_seconds=0.6) as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        meta = run_harness(
            run_dir=run_dir,
            contract_path=contract,
            out_dir=out_dir,
            max_turns=2,
            turn_timeout=0.1,
        )

    assert provider.request_count == 2
    assert meta["dnf"] is True
    assert meta["turns_completed"] == 0
    assert "timeout" in meta["dnf_reason"]


def test_dry_run_prints_cli_commands_without_calling_agents(tmp_path: Path, capsys):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    out_dir = tmp_path / "out"

    run_harness(
        run_dir=run_dir,
        contract_path=Path("spec/agents/claude-code.yaml"),
        out_dir=out_dir,
        dry_run=True,
    )
    claude = capsys.readouterr().out
    assert "prompt_delivery=stdin" in claude
    assert "claude -p --output-format json" in claude
    assert "claude -p --continue --output-format json" in claude

    run_harness(
        run_dir=run_dir,
        contract_path=Path("spec/agents/codex-cli.yaml"),
        out_dir=out_dir,
        dry_run=True,
    )
    codex = capsys.readouterr().out
    assert "codex exec --json" in codex
    assert "codex exec resume --last --json" in codex

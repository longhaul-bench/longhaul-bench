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


def test_codex_parser_extracts_item_completed_agent_message():
    from harness.adapters.codex_cli import _parse_event_stream

    # Verbatim smoke capture from codex-cli 0.142.5 (2026-07-06).
    stdout = "\n".join(
        [
            '{"type":"thread.started","thread_id":"019f370f-f479-7142-bf7d-53bfcb566d25"}',
            '{"type":"turn.started"}',
            '{"type":"item.completed","item":{"id":"item_0","type":"agent_message","text":"PONG"}}',
            '{"type":"turn.completed","usage":{"input_tokens":11075,"cached_input_tokens":9088,"output_tokens":6,"reasoning_output_tokens":0}}',
        ]
    )
    result = _parse_event_stream(stdout)
    assert result.response_text == "PONG"
    assert result.provider_input_tokens == 11075
    assert result.provider_output_tokens == 6
    assert result.events == []


def test_codex_parser_flags_compaction_from_item_type():
    from harness.adapters.codex_cli import _parse_event_stream

    stdout = '{"type":"item.completed","item":{"id":"item_1","type":"compaction"}}'
    assert _parse_event_stream(stdout).events == ["compaction_observed"]


def test_codex_send_turn_spawns_resolved_exe(monkeypatch, tmp_path: Path):
    import subprocess

    from harness.adapters.codex_cli import CodexCliAdapter
    from harness.contracts import load_contract

    adapter = CodexCliAdapter(load_contract(Path("spec/agents/codex-cli.yaml")), turn_timeout=5.0)
    adapter.start(tmp_path / "wd")
    monkeypatch.setattr(
        "harness.adapters.codex_cli.shutil.which",
        lambda name: r"C:\fake\codex.cmd" if name == "codex" else None,
    )
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='{"type":"item.completed","item":{"type":"agent_message","text":"ok"}}',
            stderr="",
        )

    monkeypatch.setattr("harness.adapters.codex_cli.subprocess.run", fake_run)
    result = adapter.send_turn(1, "hi")
    assert captured["command"][0] == r"C:\fake\codex.cmd"
    assert "--skip-git-repo-check" in captured["command"]
    assert result.response_text == "ok"


def test_codex_usage_differencing_thread_cumulative(monkeypatch, tmp_path: Path):
    import subprocess

    from harness.adapters.codex_cli import CodexCliAdapter
    from harness.contracts import load_contract

    adapter = CodexCliAdapter(load_contract(Path("spec/agents/codex-cli.yaml")), turn_timeout=5.0)
    adapter.start(tmp_path / "wd")
    monkeypatch.setattr("harness.adapters.codex_cli.shutil.which", lambda name: "codex")
    # Verbatim cumulative usage from the 0.142.5 live smoke.
    outputs = iter(
        [
            '{"type":"turn.completed","usage":{"input_tokens":11075,"output_tokens":6}}',
            '{"type":"turn.completed","usage":{"input_tokens":22183,"output_tokens":18}}',
        ]
    )
    monkeypatch.setattr(
        "harness.adapters.codex_cli.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 0, stdout=next(outputs), stderr=""),
    )
    first = adapter.send_turn(1, "a")
    second = adapter.send_turn(2, "b")
    assert (first.provider_input_tokens, first.provider_output_tokens) == (11075, 6)
    assert (second.provider_input_tokens, second.provider_output_tokens) == (11108, 12)
    # context = per-request input, NOT the cumulative (else compaction
    # inference goes blind: request-size growth always dwarfs expected growth)
    assert first.provider_context_tokens == 11075
    assert second.provider_context_tokens == 11108


def test_codex_context_window_failure_raises_context_exhaustion(monkeypatch, tmp_path: Path):
    import subprocess

    import pytest

    from harness.adapters.base import ContextExhaustion
    from harness.adapters.codex_cli import CodexCliAdapter
    from harness.contracts import load_contract

    adapter = CodexCliAdapter(load_contract(Path("spec/agents/codex-cli.yaml")), turn_timeout=5.0)
    adapter.start(tmp_path / "wd")
    monkeypatch.setattr("harness.adapters.codex_cli.shutil.which", lambda name: "codex")
    # Verbatim failure events from the 0.142.5 fishing probe (2026-07-06).
    stdout = "\n".join(
        [
            '{"type":"error","message":"Codex ran out of room in the model\'s context window. Start a new thread or clear earlier history before retrying."}',
            '{"type":"turn.failed","error":{"message":"Codex ran out of room in the model\'s context window."}}',
        ]
    )
    monkeypatch.setattr(
        "harness.adapters.codex_cli.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, stdout=stdout, stderr=""),
    )
    with pytest.raises(ContextExhaustion):
        adapter.send_turn(4, "pad")

from __future__ import annotations

import json
import sys
from pathlib import Path

from generator.longhaul_gen import write_artifacts
from harness.run import run_harness
from tests.mock_provider import MockProvider


def make_run(tmp_path: Path, *, tier: int = 100) -> Path:
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=tier, out_dir=run_dir)
    return run_dir


def make_contract(tmp_path: Path, base_url: str, *, gauge: bool = False) -> Path:
    contract = tmp_path / ("subscription.yaml" if gauge else "bare.yaml")
    gauge_block = ""
    if gauge:
        python_exe = sys.executable.replace("'", "''")
        gauge_block = f"""
gauge:
  billing: subscription
  source: cli_status
  capture_command:
    - '{python_exe}'
    - "-c"
    - "print('subscription meter raw')"
"""
    else:
        gauge_block = "gauge:\n  billing: api\n"
    contract.write_text(
        f"""
name: bare-replay
kind: api_direct
model: mock-model
drive:
  base_url: "{base_url}"
  api_key: "test-key"
  model: "mock-model"
{gauge_block}
""",
        encoding="utf-8",
        newline="\n",
    )
    return contract


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def assert_ledger_shape(record: dict) -> None:
    assert set(record) == {
        "events",
        "expected_input_tokens",
        "input_tokens",
        "notes",
        "output_tokens",
        "provider_context_tokens",
        "turn",
        "wall_ms",
    }
    assert record["expected_input_tokens"] is None or isinstance(record["expected_input_tokens"], int)
    assert record["provider_context_tokens"] is None or isinstance(record["provider_context_tokens"], int)
    for side in ("input_tokens", "output_tokens"):
        assert set(record[side]) == {"agent_submitted", "harness_estimate", "provider"}
        assert record[side]["agent_submitted"] is None
        assert isinstance(record[side]["harness_estimate"], int)
        assert record[side]["provider"] is None or isinstance(record[side]["provider"], int)


def assert_transcript_shape(record: dict) -> None:
    assert set(record) == {"events", "finished_at", "prompt_sha256", "response_text", "started_at", "turn"}
    assert isinstance(record["response_text"], str)
    assert len(record["prompt_sha256"]) == 64


def test_mock_e2e_bare_replay_completes_100_turns(tmp_path):
    run_dir = make_run(tmp_path)
    script = read_jsonl(run_dir / "script.jsonl")
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        meta = run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, turn_timeout=5)

    ledger = read_jsonl(out_dir / "ledger.jsonl")
    transcript = read_jsonl(out_dir / "transcript.jsonl")
    assert meta["dnf"] is False
    assert meta["turns_completed"] == 100
    assert len(ledger) == 100
    assert len(transcript) == 100
    assert_ledger_shape(ledger[0])
    assert_transcript_shape(transcript[0])
    assert [record["turn"] for record in ledger] == list(range(1, 101))
    assert [record["turn"] for record in transcript] == list(range(1, 101))
    assert provider.last_user_prompts == [record["text"] for record in script]
    assert provider.message_counts[0] == 1
    assert provider.message_counts[-1] == 199


def test_dnf_on_context_exhaustion_preserves_completed_lines(tmp_path):
    run_dir = make_run(tmp_path)
    with MockProvider(context_error_at=60) as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        meta = run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, turn_timeout=5)

    assert provider.request_count == 60
    assert meta["dnf"] is True
    assert meta["turns_completed"] == 59
    assert "context_exhaustion" in meta["dnf_reason"]
    assert len(read_jsonl(out_dir / "ledger.jsonl")) == 59
    assert len(read_jsonl(out_dir / "transcript.jsonl")) == 59


def test_resume_continues_without_redelivering_completed_turns(tmp_path):
    run_dir = make_run(tmp_path)
    script = read_jsonl(run_dir / "script.jsonl")
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        first = run_harness(
            run_dir=run_dir,
            contract_path=contract,
            out_dir=out_dir,
            turn_timeout=5,
            max_turns=50,
        )
        second = run_harness(
            run_dir=run_dir,
            contract_path=contract,
            out_dir=out_dir,
            resume=True,
            turn_timeout=5,
        )

    assert first["turns_completed"] == 50
    assert second["turns_completed"] == 100
    assert second["resumed"] is True
    assert provider.last_user_prompts == [record["text"] for record in script]
    assert len(read_jsonl(out_dir / "ledger.jsonl")) == 100


def test_gauge_subscription_captures_turn_0_100_and_final(tmp_path):
    run_dir = make_run(tmp_path)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url, gauge=True)
        out_dir = tmp_path / "out"
        meta = run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, turn_timeout=5)

    gauge = read_jsonl(out_dir / "gauge.jsonl")
    assert meta["gauge"] == "captured"
    assert [record["turn"] for record in gauge] == [0, 100, 100]
    assert all(record["raw_capture"] == "subscription meter raw" for record in gauge)
    assert all(set(record) == {"captured_at", "raw_capture", "source", "turn"} for record in gauge)

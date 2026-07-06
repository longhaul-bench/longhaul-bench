from __future__ import annotations

from pathlib import Path

from generator.longhaul_gen import write_artifacts
from harness.run import run_harness
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, read_jsonl


def test_provider_and_harness_estimate_are_both_recorded_independently(tmp_path: Path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, max_turns=5, turn_timeout=5)

    rows = read_jsonl(out_dir / "ledger.jsonl")
    assert len(rows) == 5
    differences = []
    for row in rows:
        assert row["input_tokens"]["provider"] is not None
        assert row["input_tokens"]["harness_estimate"] is not None
        assert row["input_tokens"]["agent_submitted"] is None
        assert row["output_tokens"]["provider"] is not None
        assert row["output_tokens"]["harness_estimate"] is not None
        assert row["output_tokens"]["agent_submitted"] is None
        differences.append(row["input_tokens"]["provider"] != row["input_tokens"]["harness_estimate"])
    assert any(differences)

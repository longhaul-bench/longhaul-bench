from __future__ import annotations

from generator.longhaul_gen import write_artifacts
from harness.run import run_harness
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, read_jsonl


def test_resume_meta_and_transcript_are_consistent(tmp_path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, max_turns=10, turn_timeout=5)
        meta = run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, resume=True, turn_timeout=5)

    transcript = read_jsonl(out_dir / "transcript.jsonl")
    assert meta["resumed"] is True
    assert meta["dnf"] is False
    assert [row["turn"] for row in transcript] == list(range(1, 101))
    assert provider.request_count == 100

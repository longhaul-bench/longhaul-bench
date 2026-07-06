from __future__ import annotations

import pytest

from harness.adapters.base import AdapterError
from harness.adapters.claude_code import _parse_claude_json
from harness.run import run_harness
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, make_run, read_jsonl


def test_bare_replay_input_estimate_tracks_full_replay(tmp_path):
    """harness_estimate for input must grow with the replayed history, not stay
    flat at per-turn prompt size — otherwise the provider/estimate cross-check
    (SCORING.md section 8) false-flags every bare-replay run."""
    run_dir = make_run(tmp_path)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.base_url)
        run_harness(
            run_dir=run_dir,
            contract_path=contract,
            out_dir=tmp_path / "out",
            max_turns=30,
        )
    ledger = read_jsonl(tmp_path / "out" / "ledger.jsonl")
    estimates = [record["input_tokens"]["harness_estimate"] for record in ledger]
    assert len(estimates) == 30
    # cumulative replay: later turns must estimate strictly more input than turn 1
    assert estimates[-1] > estimates[0] * 5
    # and growth should be broadly monotonic (each turn adds history)
    assert all(b > a for a, b in zip(estimates, estimates[1:]))


def test_claude_non_json_output_is_adapter_error_not_crash():
    with pytest.raises(AdapterError):
        _parse_claude_json("Fatal: something exploded before JSON output")

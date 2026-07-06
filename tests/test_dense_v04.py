from __future__ import annotations

import hashlib
import json

from generator.longhaul_gen import build_artifacts, build_run, write_artifacts
from generator.validator import validate_run_dir
from harness.run import run_harness
from scorer.score import score_run
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, read_jsonl


def test_dense_generation_is_deterministic_and_tail_scored(tmp_path):
    first = build_artifacts(seed=42, tier=100, density="dense")
    second = build_artifacts(seed=42, tier=100, density="dense")
    assert first == second
    assert hashlib.sha256(first["script.jsonl"]).hexdigest() == hashlib.sha256(second["script.jsonl"]).hexdigest()

    out = tmp_path / "dense"
    write_artifacts(seed=42, tier=100, density="dense", out_dir=out)
    validate_run_dir(out)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    script = read_jsonl(out / "script.jsonl")
    answers = read_jsonl(out / "answer_key.jsonl")
    assert manifest["density"] == "dense"
    assert manifest["total_turns"] > manifest["workload_turns"] == 100
    assert all(record["kind"] == "exam" for record in script if record["turn"] > 100)
    assert {answer["band"] for answer in answers if answer["band"] is not None} == {"short", "mid", "long"}
    assert {answer["probe_phase"] for answer in answers} == {"tail"}


def test_mock_dense_partial_e2e_records_v04_ledger_fields(tmp_path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, density="dense", out_dir=run_dir)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, max_turns=3, turn_timeout=5)

    ledger = read_jsonl(out_dir / "ledger.jsonl")
    assert len(ledger) == 3
    assert all(row["expected_input_tokens"] is not None for row in ledger)
    assert all(row["provider_context_tokens"] is not None for row in ledger)
    result = score_run(run_dir, out_dir)
    assert result["scores"]["band_recall"]["primary"] == "by_band"

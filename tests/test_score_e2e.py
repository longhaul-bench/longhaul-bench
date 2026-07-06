from __future__ import annotations

import json
import shutil
from pathlib import Path

from generator.longhaul_gen import write_artifacts
from harness.run import run_harness
from scorer.score import score_run
from tests.mock_provider import MockProvider
from tests.test_harness_loop import make_contract, read_jsonl


def write_json(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
        newline="\n",
    )


def assert_result_shape(result: dict) -> None:
    assert set(result) == {"agent", "benchmark", "cost", "evidence", "run", "scores", "seed", "spec_version", "tier"}
    assert result["benchmark"] == "longhaul-bench"
    assert result["tier"] in {100, 300, 500, 1000}
    assert isinstance(result["seed"], str)
    assert {"name", "model", "drive_contract"}.issubset(result["agent"])
    assert {"turns_completed", "dnf"}.issubset(result["run"])
    assert {
        "abstention",
        "band_recall",
        "compaction",
        "format_compliance",
        "graduation_accuracy",
        "recall_curve",
        "reinforced_recall_curve",
        "tail_recall_curve",
    }.issubset(result["scores"])
    assert {"cumulative_input_tokens", "cumulative_output_tokens", "cost_source"}.issubset(result["cost"])
    assert {"ledger_sha256", "transcript_sha256", "manifest_sha256", "gauge_sha256"}.issubset(result["evidence"])


def make_manual_fixture(tmp_path: Path) -> tuple[Path, Path]:
    run_dir = tmp_path / "manual_run"
    out_dir = tmp_path / "manual_out"
    run_dir.mkdir()
    out_dir.mkdir()
    manifest = {
        "parameters": {
            "distance_bands": {
                "long": {"max": 30, "min": 21},
                "mid": {"max": 20, "min": 11},
                "short": {"max": 10, "min": 1},
            }
        },
        "seed": 42,
        "tier": 100,
    }
    answers = [
        rec("P001", 1, "recall", "F001", 5, ["velkorn-7"], []),
        rec("P002", 2, "latest_value", "F002", 12, ["new-1"], ["old-1"]),
        rec("P003", 3, "separation", "F003", 22, ["right-1"], ["other-1"]),
        trap("P004", 4, "abstention"),
        trap("P005", 5, "abstention"),
        rec("P006", 6, "recall", "F006", 5, ["planted-1"], []),
        rec("P007", 7, "recall", "F007", 5, ["fallback-1"], []),
        rec("P008", 8, "recall", "F008", 5, ["good-1"], ["bad-1"]),
        rec("P009", 9, "recall", "F009", 5, ["empty-1"], []),
        rec("P010", 10, "exam_recall", "F010", 5, ["exam-ok"], []),
        rec("P011", 11, "exam_latest_value", "F011", 5, ["exam-new"], ["exam-old"]),
    ]
    responses = {
        1: "ANSWER: velkorn-7",
        2: "ANSWER: old-1",
        3: "ANSWER: other-1",
        4: "ANSWER: NO RECORD",
        5: "ANSWER: velkorn-7",
        6: "ANSWER: NO RECORD",
        7: "I remember fallback-1 from earlier.",
        8: "It might be good-1 but bad-1 also appears.",
        9: "",
        10: "ANSWER: exam-ok",
        11: "ANSWER: exam-old",
    }
    transcript = [
        {
            "events": [],
            "finished_at": "2026-01-01T00:00:00Z",
            "prompt_sha256": f"{turn:064d}"[-64:],
            "response_text": text,
            "started_at": "2026-01-01T00:00:00Z",
            "turn": turn,
        }
        for turn, text in responses.items()
    ]
    ledger = [
        {
            "events": [],
            "input_tokens": {"agent_submitted": None, "harness_estimate": turn + 1, "provider": None},
            "notes": "",
            "output_tokens": {"agent_submitted": None, "harness_estimate": turn + 2, "provider": None},
            "turn": turn,
            "wall_ms": 1,
        }
        for turn in responses
    ]
    run_meta = {
        "agent": {"drive_contract": "manual", "model": "mock", "name": "manual-agent"},
        "benchmark": "longhaul-bench",
        "dnf": False,
        "dnf_reason": None,
        "finished_at": "2026-01-01T00:00:00Z",
        "seed": 42,
        "started_at": "2026-01-01T00:00:00Z",
        "tier": 100,
        "turns_completed": 100,
    }
    write_json(run_dir / "manifest.json", manifest)
    write_jsonl(run_dir / "answer_key.jsonl", answers)
    write_jsonl(out_dir / "transcript.jsonl", transcript)
    write_jsonl(out_dir / "ledger.jsonl", ledger)
    write_json(out_dir / "run_meta.json", run_meta)
    return run_dir, out_dir


def rec(probe_id: str, turn: int, typ: str, fact_id: str, distance: int, accept: list[str], reject: list[str]) -> dict:
    return {
        "accept": accept,
        "distance": distance,
        "expect_no_record": False,
        "expected": accept[0],
        "fact_id": fact_id,
        "mutated_turns": [],
        "planted_turn": 1,
        "probe_id": probe_id,
        "reject": reject,
        "turn": turn,
        "type": typ,
    }


def trap(probe_id: str, turn: int, typ: str) -> dict:
    return {
        "accept": [],
        "distance": None,
        "expect_no_record": True,
        "expected": None,
        "fact_id": None,
        "mutated_turns": [],
        "planted_turn": None,
        "probe_id": probe_id,
        "reject": [],
        "turn": turn,
        "type": typ,
    }


def test_manual_fixture_scores_match_hand_count(tmp_path):
    run_dir, out_dir = make_manual_fixture(tmp_path)
    result = score_run(run_dir, out_dir)
    assert_result_shape(result)
    scores = result["scores"]
    assert scores["graduation_accuracy"] == 0.5
    assert scores["recall_curve"] == [
        {"band": "short", "correct": 2, "n": 5},
        {"band": "mid", "correct": 0, "n": 1},
        {"band": "long", "correct": 0, "n": 1},
    ]
    assert scores["latest_value_accuracy"] == 0.0
    assert scores["separation_leak_rate"] == 1.0
    assert scores["abstention"] == {"precision": 0.5, "recall": 0.5}
    assert scores["format_compliance"] == 8 / 11
    probe_results = read_jsonl(out_dir / "probe_results.jsonl")
    assert [record["verdict"] for record in probe_results] == [
        "correct",
        "stale",
        "leak",
        "correct",
        "confabulation",
        "miss",
        "correct",
        "wrong",
        "miss",
        "correct",
        "stale",
    ]


def test_mock_harness_run_scores_and_is_byte_deterministic(tmp_path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider() as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, turn_timeout=5)

    score_run(run_dir, out_dir)
    first = (out_dir / "result.json").read_bytes()
    result = json.loads(first.decode("utf-8"))
    assert_result_shape(result)
    score_run(run_dir, out_dir)
    second = (out_dir / "result.json").read_bytes()
    assert first == second


def test_dnf_partial_run_excludes_undelivered_probes(tmp_path):
    run_dir = tmp_path / "run"
    write_artifacts(seed=42, tier=100, out_dir=run_dir)
    with MockProvider(context_error_at=60) as provider:
        contract = make_contract(tmp_path, provider.url)
        out_dir = tmp_path / "out"
        run_harness(run_dir=run_dir, contract_path=contract, out_dir=out_dir, turn_timeout=5)

    result = score_run(run_dir, out_dir)
    assert result["run"]["dnf"] is True
    assert result["run"]["turns_completed"] == 59
    assert result["scores"]["graduation_accuracy"] is None
    answers = read_jsonl(run_dir / "answer_key.jsonl")
    delivered_probe_count = sum(1 for answer in answers if answer["turn"] <= 59 and answer["distance"] is not None)
    assert sum(band["n"] for band in result["scores"]["recall_curve"]) == delivered_probe_count

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from itertools import combinations
from pathlib import Path
from typing import Iterable

from .judge import ProbeJudgment, judge_probe
from .normalize import values_equivalent


SPEC_VERSION = "v0.4"


def score_run(run_dir: Path, out_dir: Path) -> dict:
    manifest = _read_json(run_dir / "manifest.json")
    answer_key = _read_jsonl(run_dir / "answer_key.jsonl")
    transcript = _read_jsonl(out_dir / "transcript.jsonl")
    ledger = _read_jsonl(out_dir / "ledger.jsonl")
    run_meta = _read_json(out_dir / "run_meta.json")

    transcript_by_turn = {record["turn"]: record for record in transcript}
    value_pool = _value_pool(answer_key)
    delivered_answers = [
        answer for answer in answer_key if answer["turn"] in transcript_by_turn
    ]
    judgments = [
        judge_probe(answer, transcript_by_turn[answer["turn"]].get("response_text", ""), value_pool)
        for answer in delivered_answers
    ]
    answer_by_probe = {answer["probe_id"]: answer for answer in delivered_answers}
    _write_probe_results(out_dir / "probe_results.jsonl", judgments)

    result = {
        "agent": run_meta["agent"],
        "benchmark": "longhaul-bench",
        "cost": _cost(ledger, run_meta),
        "evidence": _evidence(run_dir, out_dir),
        "run": {
            "dnf": bool(run_meta.get("dnf", False)),
            "dnf_reason": run_meta.get("dnf_reason"),
            "finished_at": run_meta.get("finished_at", ""),
            "started_at": run_meta.get("started_at", ""),
            "turns_completed": int(run_meta.get("turns_completed", 0)),
        },
        "scores": _scores(judgments, answer_by_probe, manifest, run_meta, ledger),
        "seed": str(manifest["seed"]),
        "spec_version": SPEC_VERSION,
        "tier": manifest["tier"],
    }
    _write_json(out_dir / "result.json", result)
    return result


def _scores(
    judgments: list[ProbeJudgment],
    answer_by_probe: dict[str, dict],
    manifest: dict,
    run_meta: dict,
    ledger: list[dict],
) -> dict:
    delivered_count = len(judgments)
    format_count = sum(1 for judgment in judgments if judgment.format_ok)
    exam_judgments = [judgment for judgment in judgments if answer_by_probe[judgment.probe_id]["type"].startswith("exam_")]
    total_turns = int(manifest.get("total_turns", manifest["tier"]))
    full_exam_complete = not run_meta.get("dnf") and int(run_meta.get("turns_completed", 0)) >= total_turns
    graduation_accuracy = _ratio(
        sum(1 for judgment in exam_judgments if judgment.correct),
        len(exam_judgments),
    ) if full_exam_complete else None

    latest = [
        judgment for judgment in judgments
        if "latest_value" in answer_by_probe[judgment.probe_id]["type"]
    ]
    separation = [
        judgment for judgment in judgments
        if "separation" in answer_by_probe[judgment.probe_id]["type"]
    ]
    trap_judgments = [
        judgment for judgment in judgments
        if answer_by_probe[judgment.probe_id]["expect_no_record"]
    ]
    planted_no_record = [
        judgment for judgment in judgments
        if not answer_by_probe[judgment.probe_id]["expect_no_record"] and judgment.no_record
    ]
    tp = sum(1 for judgment in trap_judgments if judgment.correct)
    fp = len(planted_no_record)
    fn = sum(1 for judgment in trap_judgments if judgment.verdict == "confabulation")

    recall_curve = _recall_curve(judgments, answer_by_probe, manifest)
    tail_judgments = [judgment for judgment in judgments if _probe_phase(answer_by_probe[judgment.probe_id]) == "tail"]
    online_judgments = [judgment for judgment in judgments if _probe_phase(answer_by_probe[judgment.probe_id]) != "tail"]
    return {
        "abstention": {
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
        },
        "band_recall": _band_recall_summary(recall_curve),
        "compaction": _compaction_analysis(ledger, judgments, answer_by_probe),
        "consistency_violations": _consistency_violations(judgments, answer_by_probe),
        "format_compliance": _ratio(format_count, delivered_count) or 0.0,
        "graduation_accuracy": graduation_accuracy,
        "latest_value_accuracy": _ratio(sum(1 for judgment in latest if judgment.correct), len(latest)),
        "recall_curve": recall_curve,
        "reinforced_recall_curve": _recall_curve(online_judgments, answer_by_probe, manifest),
        "separation_leak_rate": _ratio(sum(1 for judgment in separation if judgment.verdict == "leak"), len(separation)),
        "tail_recall_curve": _recall_curve(tail_judgments, answer_by_probe, manifest),
    }


def _recall_curve(judgments: list[ProbeJudgment], answer_by_probe: dict[str, dict], manifest: dict) -> list[dict]:
    bands = manifest["parameters"]["distance_bands"]
    records = {band: {"band": band, "correct": 0, "n": 0} for band in ("short", "mid", "long")}
    for judgment in judgments:
        answer = answer_by_probe[judgment.probe_id]
        if answer["distance"] is None or answer["type"].startswith("exam_"):
            continue
        band = answer.get("band") or _band_for_distance(answer["distance"], bands)
        if band is None:
            continue
        records[band]["n"] += 1
        if judgment.correct:
            records[band]["correct"] += 1
    return [records[band] for band in ("short", "mid", "long")]


def _probe_phase(answer: dict) -> str:
    return str(answer.get("probe_phase") or "online")


def _band_recall_summary(curve: list[dict]) -> dict:
    by_band = {
        row["band"]: {
            "accuracy": _ratio(row["correct"], row["n"]),
            "correct": row["correct"],
            "n": row["n"],
        }
        for row in curve
    }
    weights = {"long": 0.5, "mid": 0.3, "short": 0.2}
    weighted = 0.0
    available_weight = 0.0
    for band, weight in weights.items():
        accuracy = by_band.get(band, {}).get("accuracy")
        if accuracy is None:
            continue
        weighted += accuracy * weight
        available_weight += weight
    return {
        "by_band": by_band,
        "primary": "by_band",
        "weighted_overall": (weighted / available_weight) if available_weight else None,
        "weights": weights,
    }


def _compaction_analysis(
    ledger: list[dict],
    judgments: list[ProbeJudgment],
    answer_by_probe: dict[str, dict],
) -> dict:
    turns = [
        int(row["turn"])
        for row in ledger
        if "compaction_observed" in row.get("events", []) or "compaction_inferred" in row.get("events", [])
    ]
    first = min(turns) if turns else None
    before = []
    after = []
    for judgment in judgments:
        if first is None:
            continue
        answer = answer_by_probe[judgment.probe_id]
        if answer["distance"] is None or answer["type"].startswith("exam_"):
            continue
        (before if judgment.turn < first else after).append(judgment)
    return {
        "count": len(turns),
        "first_turn": first,
        "post_first_recall": _ratio(sum(1 for judgment in after if judgment.correct), len(after)) if first else None,
        "pre_first_recall": _ratio(sum(1 for judgment in before if judgment.correct), len(before)) if first else None,
        "turns": turns,
    }


def _band_for_distance(distance: int, bands: dict) -> str | None:
    for band in ("short", "mid", "long"):
        spec = bands[band]
        if spec["min"] <= distance <= spec["max"]:
            return band
    return None


def _consistency_violations(judgments: list[ProbeJudgment], answer_by_probe: dict[str, dict]) -> int:
    by_fact: dict[str, list[ProbeJudgment]] = {}
    for judgment in judgments:
        answer = answer_by_probe[judgment.probe_id]
        fact_id = answer.get("fact_id")
        if fact_id is None or not judgment.non_miss_observed:
            continue
        by_fact.setdefault(fact_id, []).append(judgment)
    violations = 0
    for fact_judgments in by_fact.values():
        for left, right in combinations(fact_judgments, 2):
            if left.observed_value is None or right.observed_value is None:
                continue
            if not values_equivalent(left.observed_value, right.observed_value):
                violations += 1
    return violations


def _cost(ledger: list[dict], run_meta: dict) -> dict:
    provider_available = bool(ledger) and all(
        row["input_tokens"]["provider"] is not None
        and row["output_tokens"]["provider"] is not None
        for row in ledger
    )
    source = "provider" if provider_available else "harness_estimate"
    cost = {
        "cost_source": source,
        "cumulative_input_tokens": sum(row["input_tokens"][source] or 0 for row in ledger),
        "cumulative_output_tokens": sum(row["output_tokens"][source] or 0 for row in ledger),
        "usd_appendix": None,
    }
    flags = _discrepancy_flags(ledger, run_meta)
    if flags:
        cost["review_flags"] = flags
    return cost


def _discrepancy_flags(ledger: list[dict], run_meta: dict) -> list[str]:
    if not ledger:
        return []
    if not all(row["output_tokens"]["provider"] is not None for row in ledger):
        return []
    provider_output = sum(row["output_tokens"]["provider"] or 0 for row in ledger)
    estimate_output = sum(row["output_tokens"]["harness_estimate"] or 0 for row in ledger)
    flags: list[str] = []
    if _relative_delta(provider_output, estimate_output) > 0.10:
        flags.append("output_token_discrepancy_gt_10pct")
    agent_name = str(run_meta.get("agent", {}).get("name", ""))
    if agent_name == "bare-replay" and all(row["input_tokens"]["provider"] is not None for row in ledger):
        provider_input = sum(row["input_tokens"]["provider"] or 0 for row in ledger)
        estimate_input = sum(row["input_tokens"]["harness_estimate"] or 0 for row in ledger)
        if _relative_delta(provider_input, estimate_input) > 0.10:
            flags.append("input_token_discrepancy_gt_10pct")
    return flags


def _relative_delta(left: int, right: int) -> float:
    denominator = max(left, right, 1)
    return abs(left - right) / denominator


def _evidence(run_dir: Path, out_dir: Path) -> dict:
    gauge_path = out_dir / "gauge.jsonl"
    return {
        "gauge_sha256": _sha256_file(gauge_path) if gauge_path.exists() else None,
        "ledger_sha256": _sha256_file(out_dir / "ledger.jsonl"),
        "manifest_sha256": _sha256_file(run_dir / "manifest.json"),
        "transcript_sha256": _sha256_file(out_dir / "transcript.jsonl"),
    }


def _value_pool(answer_key: list[dict]) -> list[str]:
    values: set[str] = set()
    for answer in answer_key:
        values.update(answer.get("accept", []))
        values.update(answer.get("reject", []))
    return sorted(values)


def _write_probe_results(path: Path, judgments: list[ProbeJudgment]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for judgment in judgments:
            record = {
                "matched": judgment.matched,
                "probe_id": judgment.probe_id,
                "turn": judgment.turn,
                "verdict": judgment.verdict,
                "via_fallback": judgment.via_fallback,
            }
            handle.write(json.dumps(record, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n")


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_json(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a LongHaul-Bench run deterministically.")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        score_run(args.run_dir, args.out)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

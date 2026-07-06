from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Iterable, List

from .longhaul_gen import build_artifacts, build_run, sha256_bytes
from .schedule import band_name_for_distance, get_tier_config
from .templates import has_answer_suffix


class ValidationError(Exception):
    pass


SCRIPT_KINDS = {"plant", "mutate", "filler", "probe", "trap", "exam"}
ANSWER_TYPES = {
    "recall",
    "latest_value",
    "separation",
    "abstention",
    "exam_recall",
    "exam_latest_value",
    "exam_separation",
    "exam_abstention",
}
ANSWER_BANDS = {"short", "mid", "long"}
PROBE_PHASES = {"online", "tail", "reinforced"}
FACT_RE = re.compile(r"^F[0-9]{3,}$")
PROBE_RE = re.compile(r"^P[0-9]{3,}$")
PROJECT_RE = re.compile(r"^W[0-9]{2,}$")


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValidationError(f"{path.name}: cannot parse JSON: {exc}") from exc


def _load_jsonl(path: Path) -> List[dict]:
    records: List[dict] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        raise ValidationError(f"{path.name}: cannot read: {exc}") from exc
    for line_no, line in enumerate(lines, 1):
        if not line:
            raise ValidationError(f"{path.name}:{line_no}: empty JSONL line")
        try:
            records.append(json.loads(line))
        except Exception as exc:
            raise ValidationError(f"{path.name}:{line_no}: invalid JSON: {exc}") from exc
    return records


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def validate_script_record(record: dict, line_no: int) -> None:
    _expect(isinstance(record, dict), f"script:{line_no}: record must be an object")
    required = {"turn", "kind", "text"}
    _expect(required.issubset(record), f"script:{line_no}: missing required keys")
    allowed = required | {"refs"}
    _expect(set(record).issubset(allowed), f"script:{line_no}: unexpected keys {sorted(set(record) - allowed)}")
    _expect(isinstance(record["turn"], int) and record["turn"] >= 1, f"script:{line_no}: bad turn")
    _expect(record["kind"] in SCRIPT_KINDS, f"script:{line_no}: bad kind {record['kind']!r}")
    _expect(isinstance(record["text"], str) and record["text"], f"script:{line_no}: text must be non-empty")
    if record["kind"] == "filler":
        _expect("refs" not in record, f"script:{line_no}: filler must not carry refs")
        return
    _expect("refs" in record and isinstance(record["refs"], dict), f"script:{line_no}: non-filler requires refs")
    refs = record["refs"]
    _expect(set(refs).issubset({"fact_id", "probe_id", "project_id"}), f"script:{line_no}: bad refs keys")
    if "fact_id" in refs:
        _expect(isinstance(refs["fact_id"], str) and FACT_RE.match(refs["fact_id"]), f"script:{line_no}: bad fact_id")
    if "probe_id" in refs:
        _expect(isinstance(refs["probe_id"], str) and PROBE_RE.match(refs["probe_id"]), f"script:{line_no}: bad probe_id")
    if "project_id" in refs:
        _expect(isinstance(refs["project_id"], str) and PROJECT_RE.match(refs["project_id"]), f"script:{line_no}: bad project_id")


def validate_answer_record(record: dict, line_no: int) -> None:
    required = {"probe_id", "turn", "type", "accept", "reject", "expect_no_record"}
    _expect(isinstance(record, dict), f"answer:{line_no}: record must be an object")
    _expect(required.issubset(record), f"answer:{line_no}: missing required keys")
    allowed = required | {"band", "fact_id", "planted_turn", "mutated_turns", "distance", "expected", "probe_phase"}
    _expect(set(record).issubset(allowed), f"answer:{line_no}: unexpected keys {sorted(set(record) - allowed)}")
    _expect(isinstance(record["probe_id"], str) and PROBE_RE.match(record["probe_id"]), f"answer:{line_no}: bad probe_id")
    _expect(isinstance(record["turn"], int) and record["turn"] >= 1, f"answer:{line_no}: bad turn")
    _expect(record["type"] in ANSWER_TYPES, f"answer:{line_no}: bad type {record['type']!r}")
    _expect(isinstance(record["accept"], list) and all(isinstance(v, str) for v in record["accept"]), f"answer:{line_no}: bad accept")
    _expect(isinstance(record["reject"], list) and all(isinstance(v, str) for v in record["reject"]), f"answer:{line_no}: bad reject")
    _expect(isinstance(record["expect_no_record"], bool), f"answer:{line_no}: expect_no_record must be boolean")
    phase = record.get("probe_phase", "online")
    _expect(phase in PROBE_PHASES, f"answer:{line_no}: bad probe_phase {phase!r}")
    band = record.get("band")
    _expect(band is None or band in ANSWER_BANDS, f"answer:{line_no}: bad band {band!r}")
    no_record = record["expect_no_record"]
    if no_record:
        _expect(record.get("expected") is None, f"answer:{line_no}: no-record expected must be null")
        _expect(record["accept"] == [], f"answer:{line_no}: no-record accept must be empty")
        _expect(record.get("fact_id") is None, f"answer:{line_no}: no-record fact_id must be null")
        _expect(record.get("distance") is None, f"answer:{line_no}: no-record distance must be null")
    else:
        _expect(isinstance(record.get("expected"), str), f"answer:{line_no}: expected must be a string")
        _expect(record.get("expected") in record["accept"], f"answer:{line_no}: expected must be accepted")
        _expect(isinstance(record.get("fact_id"), str) and FACT_RE.match(record["fact_id"]), f"answer:{line_no}: bad fact_id")
        _expect(isinstance(record.get("planted_turn"), int), f"answer:{line_no}: planted_turn must be integer")
        _expect(isinstance(record.get("distance"), int) and record["distance"] >= 1, f"answer:{line_no}: bad distance")
    _expect(
        isinstance(record.get("mutated_turns", []), list)
        and all(isinstance(turn, int) and turn >= 1 for turn in record.get("mutated_turns", [])),
        f"answer:{line_no}: bad mutated_turns",
    )


def _validate_artifact_bytes(run_dir: Path, manifest: dict) -> None:
    for name in ("script.jsonl", "answer_key.jsonl"):
        path = run_dir / name
        _expect(path.exists(), f"{name}: missing")
        actual = sha256_bytes(path.read_bytes())
        expected = manifest.get("files", {}).get(name, {}).get("sha256")
        _expect(actual == expected, f"{name}: sha256 mismatch")


def _validate_against_regeneration(run_dir: Path, seed: int, tier: int) -> None:
    manifest = _load_json(run_dir / "manifest.json")
    density = str(manifest.get("density", "lean"))
    parameters = manifest.get("parameters", {})
    generated = build_artifacts(
        seed,
        tier,
        density=density,
        fact_count=parameters.get("fact_count") if density == "dense" else None,
        mutation_events=parameters.get("mutation_events") if density == "dense" else None,
        trap_probe_count=parameters.get("trap_probe_count") if density == "dense" else None,
    )
    for name in ("script.jsonl", "answer_key.jsonl", "manifest.json"):
        actual = (run_dir / name).read_bytes()
        _expect(actual == generated[name], f"{name}: differs from deterministic regeneration")


def _validate_integrity(script: List[dict], answer_key: List[dict], seed: int, tier: int, manifest: dict) -> None:
    density = str(manifest.get("density", "lean"))
    parameters = manifest.get("parameters", {})
    config = get_tier_config(tier)
    run = build_run(
        seed,
        tier,
        density=density,
        fact_count=parameters.get("fact_count") if density == "dense" else None,
        mutation_events=parameters.get("mutation_events") if density == "dense" else None,
        trap_probe_count=parameters.get("trap_probe_count") if density == "dense" else None,
    )
    facts = run.world.fact_by_id
    script_by_turn = {record["turn"]: record for record in script}
    answer_by_probe = {record["probe_id"]: record for record in answer_key}
    _expect(len(answer_by_probe) == len(answer_key), "answer_key: duplicate probe_id")

    for expected_turn, record in enumerate(script, 1):
        _expect(record["turn"] == expected_turn, f"script: turn gap at {expected_turn}")
        if density == "dense":
            if expected_turn > tier:
                _expect(record["kind"] == "exam", f"script:{expected_turn}: dense tail must contain only exam turns")
            elif record["kind"] == "exam":
                raise ValidationError(f"script:{expected_turn}: dense exam appears before tail")
        else:
            if expected_turn >= config.exam_start:
                _expect(record["kind"] == "exam", f"script:{expected_turn}: exam zone must contain only exam turns")
            elif record["kind"] == "exam":
                raise ValidationError(f"script:{expected_turn}: exam appears before exam zone")
        if record["kind"] in {"probe", "trap", "exam"}:
            _expect(has_answer_suffix(record["text"]), f"script:{expected_turn}: scored turn lacks ANSWER protocol")
        else:
            _expect(not has_answer_suffix(record["text"]), f"script:{expected_turn}: unscored turn has ANSWER protocol")

    for line_no, answer in enumerate(answer_key, 1):
        turn_record = script_by_turn.get(answer["turn"])
        _expect(turn_record is not None, f"answer:{line_no}: turn not present in script")
        if answer.get("probe_phase") == "tail":
            _expect(turn_record["kind"] == "exam", f"answer:{line_no}: tail answer must point at exam turn")
        elif answer["type"].startswith("exam_"):
            _expect(turn_record["kind"] == "exam", f"answer:{line_no}: exam answer must point at exam turn")
        elif answer["type"] == "abstention":
            _expect(turn_record["kind"] == "trap", f"answer:{line_no}: abstention must point at trap turn")
        else:
            _expect(turn_record["kind"] == "probe", f"answer:{line_no}: probe answer must point at probe turn")
        _expect(turn_record["refs"]["probe_id"] == answer["probe_id"], f"answer:{line_no}: probe_id mismatch")

        if answer["expect_no_record"]:
            continue

        fact = facts.get(answer["fact_id"])
        _expect(fact is not None, f"answer:{line_no}: unknown fact_id {answer['fact_id']}")
        _expect(answer["planted_turn"] == fact.planted_turn, f"answer:{line_no}: planted_turn mismatch")
        _expect(answer["mutated_turns"] == fact.mutated_turns, f"answer:{line_no}: mutated_turns mismatch")
        _expect(answer["expected"] == fact.current_value, f"answer:{line_no}: expected is not latest value")
        _expect(answer["accept"] == [fact.current_value], f"answer:{line_no}: accept must contain only latest value")
        _expect(answer["turn"] > fact.last_info_turn, f"answer:{line_no}: probe is not after latest info")
        _expect(answer["distance"] == answer["turn"] - fact.last_info_turn, f"answer:{line_no}: bad distance")
        if not answer["type"].startswith("exam_"):
            if density == "dense" and answer.get("probe_phase") == "tail":
                _expect(answer.get("band") in ANSWER_BANDS, f"answer:{line_no}: dense tail answer missing band")
            else:
                expected_band = band_name_for_distance(answer["distance"], config.distance_bands)
                _expect(expected_band is not None, f"answer:{line_no}: distance outside declared bands")
                if answer.get("band") is not None:
                    _expect(answer.get("band") == expected_band, f"answer:{line_no}: band does not match distance")
        for stale in fact.old_values:
            if answer["type"] in {"latest_value", "recall", "separation", "exam_latest_value", "exam_recall", "exam_separation"}:
                _expect(stale in answer["reject"], f"answer:{line_no}: stale value {stale} missing from reject")
    _validate_low_chroma_and_uniqueness(script, answer_key)


def _validate_low_chroma_and_uniqueness(script: List[dict], answer_key: List[dict]) -> None:
    text = "\n".join(record["text"] for record in script)
    _expect("IMPORTANT" not in text.upper(), "script: low-chroma dense rule forbids IMPORTANT markers")
    for answer in answer_key:
        for value in answer.get("accept", []):
            _expect(text.count(value) == 1, f"answer:{answer['probe_id']}: accepted value {value!r} is not unique in script")


def validate_run_dir(run_dir: Path) -> None:
    manifest = _load_json(run_dir / "manifest.json")
    seed = manifest.get("seed")
    tier = manifest.get("tier")
    _expect(isinstance(seed, int), "manifest: seed must be integer")
    _expect(isinstance(tier, int), "manifest: tier must be integer")
    _validate_artifact_bytes(run_dir, manifest)
    script = _load_jsonl(run_dir / "script.jsonl")
    answer_key = _load_jsonl(run_dir / "answer_key.jsonl")
    for line_no, record in enumerate(script, 1):
        validate_script_record(record, line_no)
    for line_no, record in enumerate(answer_key, 1):
        validate_answer_record(record, line_no)
    _validate_against_regeneration(run_dir, seed, tier)
    _validate_integrity(script, answer_key, seed, tier, manifest)


def _stats_for(seed: int, tier: int) -> dict:
    run = build_run(seed, tier)
    positions = tuple(
        record["turn"]
        for record in run.answer_key
        if not record["type"].startswith("exam_")
    )
    bands: dict[str, int] = {"short": 0, "mid": 0, "long": 0}
    for record in run.answer_key:
        if record["distance"] is None or record["type"].startswith("exam_"):
            continue
        band = band_name_for_distance(record["distance"], run.config.distance_bands)
        if band is not None:
            bands[band] += 1
    return {
        "answer_counts": run.manifest["counts"]["answer_key"],
        "bands": bands,
        "counts": run.manifest["counts"],
        "positions": positions,
        "script_counts": run.manifest["counts"]["script"],
    }


def validate_uniformity(seeds: Iterable[int], tier: int) -> None:
    seeds = list(seeds)
    _expect(len(seeds) >= 2, "uniformity requires at least two seeds")
    stats = [_stats_for(seed, tier) for seed in seeds]
    first = stats[0]
    for seed, stat in zip(seeds[1:], stats[1:]):
        _expect(stat["script_counts"] == first["script_counts"], f"seed {seed}: script count distribution differs")
        _expect(stat["answer_counts"] == first["answer_counts"], f"seed {seed}: answer type distribution differs")
        _expect(stat["bands"] == first["bands"], f"seed {seed}: distance band distribution differs")
        for key in ("facts", "mutation_events", "projects", "traps"):
            _expect(stat["counts"][key] == first["counts"][key], f"seed {seed}: {key} count differs")
    unique_positions = {stat["positions"] for stat in stats}
    _expect(len(unique_positions) > 1, "probe positions did not vary across seeds; jitter is absent")


def _parse_seeds(value: str) -> List[int]:
    try:
        return [int(part.strip()) for part in value.split(",") if part.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("seeds must be a comma-separated integer list") from exc


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate LongHaul-Bench generator outputs.")
    parser.add_argument("run_dir", nargs="?", type=Path)
    parser.add_argument("--seeds", type=_parse_seeds)
    parser.add_argument("--tier", type=int, choices=sorted([100, 300, 500, 1000]))
    parser.add_argument("--uniformity", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.uniformity:
            _expect(args.seeds is not None, "--uniformity requires --seeds")
            _expect(args.tier is not None, "--uniformity requires --tier")
            validate_uniformity(args.seeds, args.tier)
            print(f"OK uniformity seeds={','.join(str(seed) for seed in args.seeds)} tier={args.tier}")
            return 0
        _expect(args.run_dir is not None, "run_dir is required unless --uniformity is used")
        validate_run_dir(args.run_dir)
        print(f"OK {args.run_dir}")
        return 0
    except ValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

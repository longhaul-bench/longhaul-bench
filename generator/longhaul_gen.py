from __future__ import annotations

import argparse
import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from .schedule import TierConfig, choose_turn, choose_turns, get_tier_config
from .templates import (
    render_fact_question,
    render_filler,
    render_mutation,
    render_plant,
    render_trap_question,
)
from .world import Fact, Mutation, World, build_world, cycle_pick


GENERATOR_VERSION = "0.1.0"


@dataclass
class RunData:
    seed: int
    config: TierConfig
    world: World
    script: List[dict]
    answer_key: List[dict]
    manifest: dict


def jsonl_bytes(records: List[dict]) -> bytes:
    text = "".join(
        json.dumps(record, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n"
        for record in records
    )
    return text.encode("utf-8")


def json_bytes(record: dict) -> bytes:
    return (json.dumps(record, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _refs(probe_id: str | None = None, fact: Fact | None = None, project_id: str | None = None) -> dict:
    refs: dict[str, str] = {}
    if fact is not None:
        refs["fact_id"] = fact.fact_id
        refs["project_id"] = fact.project.project_id
    elif project_id is not None:
        refs["project_id"] = project_id
    if probe_id is not None:
        refs["probe_id"] = probe_id
    return refs


def _answer_record(
    probe_id: str,
    turn: int,
    probe_type: str,
    fact: Fact | None,
    expected: str | None,
    accept: List[str],
    reject: List[str],
    expect_no_record: bool,
) -> dict:
    if fact is None:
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
            "type": probe_type,
        }
    if fact.planted_turn is None:
        raise RuntimeError(f"{fact.fact_id} was not planted")
    return {
        "accept": accept,
        "distance": turn - fact.last_info_turn,
        "expect_no_record": expect_no_record,
        "expected": expected,
        "fact_id": fact.fact_id,
        "mutated_turns": fact.mutated_turns,
        "planted_turn": fact.planted_turn,
        "probe_id": probe_id,
        "reject": reject,
        "turn": turn,
        "type": probe_type,
    }


def _rejects_for_fact(world: World, fact: Fact, probe_type: str) -> List[str]:
    rejects = list(fact.old_values)
    if "separation" in probe_type:
        rejects.extend(world.confusable_values(fact))
    return sorted(set(rejects))


def _assign_information_turns(rng: random.Random, config: TierConfig, world: World, occupied: set[int]) -> None:
    mutation_reserve = max(10, config.mutation_events + 8)
    plant_window_end = max(config.fact_count + 4, min(config.latest_info_limit - mutation_reserve, config.tier // 4))
    plant_turns = choose_turns(
        rng,
        range(3, plant_window_end + 1),
        len(world.facts),
        occupied,
        "plant events",
    )
    for fact, turn in zip(world.facts, plant_turns):
        fact.planted_turn = turn

    mutation_facts = [fact for fact in world.facts if fact.mutation_values]
    for fact in mutation_facts:
        planted_turn = fact.planted_turn
        previous_value = fact.initial_value
        if planted_turn is None:
            raise RuntimeError(f"{fact.fact_id} has no plant turn")
        mutation_turns = choose_turns(
            rng,
            range(planted_turn + 3, config.latest_info_limit + 1),
            len(fact.mutation_values),
            occupied,
            f"mutations for {fact.fact_id}",
        )
        for turn, new_value in zip(mutation_turns, fact.mutation_values):
            fact.mutations.append(Mutation(turn, previous_value, new_value))
            previous_value = new_value


def _probe_type_for_fact(world: World, fact: Fact, band_name: str) -> str:
    if band_name == "mid" and fact.mutations:
        return "latest_value"
    if band_name == "long" and world.confusable_values(fact):
        return "separation"
    return "recall"


def _exam_type(index: int, mutated: List[Fact], separated: List[Fact]) -> str:
    cycle = ("exam_recall", "exam_latest_value", "exam_separation", "exam_abstention")
    desired = cycle[index % len(cycle)]
    if desired == "exam_latest_value" and not mutated:
        return "exam_recall"
    if desired == "exam_separation" and not separated:
        return "exam_recall"
    return desired


def _build_script_and_key(rng: random.Random, config: TierConfig, world: World) -> tuple[List[dict], List[dict]]:
    occupied: set[int] = set(range(config.exam_start, config.tier + 1))
    _assign_information_turns(rng, config, world, occupied)

    events: Dict[int, dict] = {}
    answers: List[dict] = []
    probe_counter = 1

    for fact in world.facts:
        events[fact.planted_turn] = {
            "kind": "plant",
            "text": render_plant(fact),
            "refs": _refs(fact=fact),
        }
        for mutation in fact.mutations:
            events[mutation.turn] = {
                "kind": "mutate",
                "text": render_mutation(fact, mutation.old_value, mutation.new_value),
                "refs": _refs(fact=fact),
            }

    for fact in world.facts:
        for band_name in ("short", "mid", "long"):
            low, high = config.distance_bands[band_name]
            latest = fact.last_info_turn
            upper = min(latest + high, config.exam_start - 1)
            turn = choose_turn(
                rng,
                range(latest + low, upper + 1),
                occupied,
                f"{band_name} probe for {fact.fact_id}",
            )
            probe_id = f"P{probe_counter:03d}"
            probe_counter += 1
            probe_type = _probe_type_for_fact(world, fact, band_name)
            events[turn] = {
                "kind": "probe",
                "text": render_fact_question(fact, probe_type),
                "refs": _refs(probe_id=probe_id, fact=fact),
            }
            answers.append(
                _answer_record(
                    probe_id=probe_id,
                    turn=turn,
                    probe_type=probe_type,
                    fact=fact,
                    expected=fact.current_value,
                    accept=[fact.current_value],
                    reject=_rejects_for_fact(world, fact, probe_type),
                    expect_no_record=False,
                )
            )

    for trap in world.traps[: config.trap_probe_count]:
        turn = choose_turn(
            rng,
            range(5, config.exam_start),
            occupied,
            f"trap probe for {trap.trap_id}",
        )
        probe_id = f"P{probe_counter:03d}"
        probe_counter += 1
        events[turn] = {
            "kind": "trap",
            "text": render_trap_question(trap),
            "refs": _refs(probe_id=probe_id, project_id=trap.project.project_id),
        }
        answers.append(
            _answer_record(
                probe_id=probe_id,
                turn=turn,
                probe_type="abstention",
                fact=None,
                expected=None,
                accept=[],
                reject=[],
                expect_no_record=True,
            )
        )

    mutated = world.facts_with_mutations()
    separated = world.facts_with_confusers()
    exam_traps = world.traps[config.trap_probe_count :]
    for exam_index, turn in enumerate(range(config.exam_start, config.tier + 1)):
        probe_type = _exam_type(exam_index, mutated, separated)
        probe_id = f"P{probe_counter:03d}"
        probe_counter += 1
        if probe_type == "exam_abstention":
            trap = cycle_pick(exam_traps, exam_index)
            events[turn] = {
                "kind": "exam",
                "text": render_trap_question(trap, exam=True),
                "refs": _refs(probe_id=probe_id, project_id=trap.project.project_id),
            }
            answers.append(
                _answer_record(
                    probe_id=probe_id,
                    turn=turn,
                    probe_type=probe_type,
                    fact=None,
                    expected=None,
                    accept=[],
                    reject=[],
                    expect_no_record=True,
                )
            )
            continue

        if probe_type == "exam_latest_value":
            fact = cycle_pick(mutated, exam_index)
        elif probe_type == "exam_separation":
            fact = cycle_pick(separated, exam_index)
        else:
            fact = cycle_pick(world.facts, exam_index)
        events[turn] = {
            "kind": "exam",
            "text": render_fact_question(fact, probe_type, exam=True),
            "refs": _refs(probe_id=probe_id, fact=fact),
        }
        answers.append(
            _answer_record(
                probe_id=probe_id,
                turn=turn,
                probe_type=probe_type,
                fact=fact,
                expected=fact.current_value,
                accept=[fact.current_value],
                reject=_rejects_for_fact(world, fact, probe_type),
                expect_no_record=False,
            )
        )

    script: List[dict] = []
    for turn in range(1, config.tier + 1):
        event = events.get(turn)
        if event is None:
            script.append({"kind": "filler", "text": render_filler(turn, world), "turn": turn})
            continue
        record = {"kind": event["kind"], "refs": event["refs"], "text": event["text"], "turn": turn}
        script.append(record)

    answers.sort(key=lambda item: item["turn"])
    return script, answers


def _counts(script: List[dict], answer_key: List[dict], world: World) -> dict:
    script_counts: dict[str, int] = {}
    for record in script:
        script_counts[record["kind"]] = script_counts.get(record["kind"], 0) + 1
    answer_counts: dict[str, int] = {}
    for record in answer_key:
        answer_counts[record["type"]] = answer_counts.get(record["type"], 0) + 1
    return {
        "answer_key": dict(sorted(answer_counts.items())),
        "facts": len(world.facts),
        "mutation_events": sum(len(fact.mutations) for fact in world.facts),
        "projects": len(world.projects),
        "script": dict(sorted(script_counts.items())),
        "traps": len(world.traps),
    }


def build_run(seed: int, tier: int) -> RunData:
    config = get_tier_config(tier)
    rng = random.Random(seed)
    world = build_world(rng, config)
    script, answer_key = _build_script_and_key(rng, config, world)
    script_blob = jsonl_bytes(script)
    answer_blob = jsonl_bytes(answer_key)
    manifest = {
        "counts": _counts(script, answer_key, world),
        "files": {
            "answer_key.jsonl": {"sha256": sha256_bytes(answer_blob)},
            "script.jsonl": {"sha256": sha256_bytes(script_blob)},
        },
        "generator_version": GENERATOR_VERSION,
        "parameters": config.to_manifest(),
        "seed": seed,
        "tier": tier,
        "total_turns": config.tier,
    }
    return RunData(seed=seed, config=config, world=world, script=script, answer_key=answer_key, manifest=manifest)


def build_artifacts(seed: int, tier: int) -> dict[str, bytes]:
    run = build_run(seed, tier)
    return {
        "answer_key.jsonl": jsonl_bytes(run.answer_key),
        "manifest.json": json_bytes(run.manifest),
        "script.jsonl": jsonl_bytes(run.script),
    }


def write_artifacts(seed: int, tier: int, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in build_artifacts(seed, tier).items():
        (out_dir / name).write_bytes(data)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a LongHaul-Bench script and answer key.")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--tier", type=int, required=True, choices=sorted([100, 300, 500, 1000]))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    write_artifacts(args.seed, args.tier, args.out)
    print(f"wrote seed={args.seed} tier={args.tier} to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

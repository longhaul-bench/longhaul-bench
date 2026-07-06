from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Sequence

from .schedule import TierConfig


COMMON_WORD_BLOCKLIST = {
    "about",
    "after",
    "agent",
    "alert",
    "alpha",
    "basic",
    "bench",
    "brown",
    "build",
    "camel",
    "clean",
    "delta",
    "final",
    "green",
    "happy",
    "human",
    "issue",
    "light",
    "local",
    "magic",
    "model",
    "other",
    "paper",
    "pilot",
    "plain",
    "plant",
    "probe",
    "quick",
    "quiet",
    "reply",
    "right",
    "route",
    "score",
    "small",
    "state",
    "table",
    "token",
    "value",
    "world",
}

CONSONANTS = ("b", "d", "f", "g", "k", "l", "m", "n", "p", "r", "s", "t", "v", "z")
VOWELS = ("a", "e", "i", "o", "u")
CODAS = ("", "", "", "l", "n", "r", "s", "t")

ATTRIBUTES = (
    "access code",
    "handoff marker",
    "release crate",
    "budget token",
    "review lane",
    "risk flag",
    "checkpoint label",
    "archive slot",
    "routing key",
    "fallback tag",
    "audit bead",
    "merge signal",
)

ENTITY_ROLES = ("coordinator", "artifact", "checkpoint", "quantity")


@dataclass(frozen=True)
class Project:
    project_id: str
    name: str


@dataclass
class Mutation:
    turn: int
    old_value: str
    new_value: str


@dataclass
class Fact:
    fact_id: str
    project: Project
    entity_name: str
    entity_role: str
    attribute: str
    initial_value: str
    mutation_values: List[str] = field(default_factory=list)
    planted_turn: int | None = None
    mutations: List[Mutation] = field(default_factory=list)

    @property
    def current_value(self) -> str:
        if self.mutations:
            return self.mutations[-1].new_value
        return self.initial_value

    @property
    def old_values(self) -> List[str]:
        values: List[str] = []
        if self.mutations:
            values.append(self.initial_value)
            values.extend(mutation.new_value for mutation in self.mutations[:-1])
        return values

    @property
    def mutated_turns(self) -> List[int]:
        return [mutation.turn for mutation in self.mutations]

    @property
    def last_info_turn(self) -> int:
        if self.mutations:
            return self.mutations[-1].turn
        if self.planted_turn is None:
            raise RuntimeError(f"{self.fact_id} has no planted_turn")
        return self.planted_turn


@dataclass(frozen=True)
class Trap:
    trap_id: str
    project: Project
    entity_name: str
    entity_role: str
    attribute: str


@dataclass
class World:
    projects: List[Project]
    facts: List[Fact]
    traps: List[Trap]

    @property
    def fact_by_id(self) -> Dict[str, Fact]:
        return {fact.fact_id: fact for fact in self.facts}

    def confusable_values(self, fact: Fact) -> List[str]:
        values = [
            other.current_value
            for other in self.facts
            if other.fact_id != fact.fact_id
            and other.attribute == fact.attribute
            and other.project.project_id != fact.project.project_id
        ]
        return sorted(set(values))

    def facts_with_mutations(self) -> List[Fact]:
        return [fact for fact in self.facts if fact.mutation_values or fact.mutations]

    def facts_with_confusers(self) -> List[Fact]:
        return [fact for fact in self.facts if self.confusable_values(fact)]


def coin_token(rng, used: set[str], min_length: int = 5) -> str:
    while True:
        syllable_count = rng.choice((3, 3, 4))
        token = "".join(
            rng.choice(CONSONANTS) + rng.choice(VOWELS) + rng.choice(CODAS)
            for _ in range(syllable_count)
        )
        token = token[:12]
        if len(token) >= min_length and token not in used and token not in COMMON_WORD_BLOCKLIST:
            used.add(token)
            return token


def coin_value(rng, used: set[str]) -> str:
    return f"{coin_token(rng, used)}-{rng.randint(10, 99)}"


def _mutation_counts(config: TierConfig) -> List[int]:
    counts = [0] * config.fact_count
    double_mutation_facts = 0 if config.mutation_events < 6 else max(1, config.mutation_events // 4)
    single_mutation_facts = config.mutation_events - (double_mutation_facts * 2)
    mutated_fact_count = single_mutation_facts + double_mutation_facts
    if mutated_fact_count > config.fact_count:
        raise ValueError("mutation configuration exceeds fact count")
    for idx in range(mutated_fact_count):
        counts[idx] = 1
    for idx in range(double_mutation_facts):
        counts[idx] += 1
    return counts


def build_world(rng, config: TierConfig) -> World:
    used_tokens: set[str] = set()
    projects = [
        Project(project_id=f"W{index + 1:02d}", name=coin_token(rng, used_tokens))
        for index in range(config.project_count)
    ]

    mutation_counts = _mutation_counts(config)
    shuffled_fact_indexes = list(range(config.fact_count))
    rng.shuffle(shuffled_fact_indexes)
    mutation_count_by_fact = {
        fact_index: mutation_counts[rank]
        for rank, fact_index in enumerate(shuffled_fact_indexes)
    }

    facts: List[Fact] = []
    for index in range(config.fact_count):
        project = projects[index % config.project_count]
        attribute = ATTRIBUTES[(index // config.project_count) % len(ATTRIBUTES)]
        mutation_values = [
            coin_value(rng, used_tokens)
            for _ in range(mutation_count_by_fact.get(index, 0))
        ]
        facts.append(
            Fact(
                fact_id=f"F{index + 1:03d}",
                project=project,
                entity_name=coin_token(rng, used_tokens),
                entity_role=ENTITY_ROLES[index % len(ENTITY_ROLES)],
                attribute=attribute,
                initial_value=coin_value(rng, used_tokens),
                mutation_values=mutation_values,
            )
        )

    traps: List[Trap] = []
    planted_pairs = {(fact.entity_name, fact.attribute) for fact in facts}
    used_trap_pairs: set[tuple[str, str]] = set()
    trap_target_count = config.trap_probe_count + config.exam_count
    while len(traps) < trap_target_count:
        fact = rng.choice(facts)
        attribute = rng.choice(ATTRIBUTES)
        pair = (fact.entity_name, attribute)
        if pair in planted_pairs or pair in used_trap_pairs:
            continue
        used_trap_pairs.add(pair)
        traps.append(
            Trap(
                trap_id=f"T{len(traps) + 1:03d}",
                project=fact.project,
                entity_name=fact.entity_name,
                entity_role=fact.entity_role,
                attribute=attribute,
            )
        )

    return World(projects=projects, facts=facts, traps=traps)


def cycle_pick(items: Sequence, index: int):
    if not items:
        raise RuntimeError("cannot pick from an empty sequence")
    return items[index % len(items)]

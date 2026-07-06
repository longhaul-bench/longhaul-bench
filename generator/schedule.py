from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple


DistanceBands = Dict[str, Tuple[int, int]]


@dataclass(frozen=True)
class TierConfig:
    tier: int
    project_count: int
    fact_count: int
    mutation_events: int
    trap_probe_count: int
    distance_bands: DistanceBands

    @property
    def exam_count(self) -> int:
        return max(1, self.tier // 10)

    @property
    def exam_start(self) -> int:
        return self.tier - self.exam_count + 1

    @property
    def latest_info_limit(self) -> int:
        long_high = self.distance_bands["long"][1]
        return self.exam_start - long_high - 1

    def to_manifest(self) -> dict:
        return {
            "tier": self.tier,
            "project_count": self.project_count,
            "fact_count": self.fact_count,
            "mutation_events": self.mutation_events,
            "trap_probe_count": self.trap_probe_count,
            "exam_count": self.exam_count,
            "exam_start": self.exam_start,
            "distance_bands": {
                name: {"min": band[0], "max": band[1]}
                for name, band in self.distance_bands.items()
            },
        }


TIER_CONFIGS: dict[int, TierConfig] = {
    100: TierConfig(
        tier=100,
        project_count=3,
        fact_count=8,
        mutation_events=3,
        trap_probe_count=5,
        distance_bands={
            "short": (6, 14),
            "mid": (20, 34),
            "long": (42, 58),
        },
    ),
    300: TierConfig(
        tier=300,
        project_count=3,
        fact_count=16,
        mutation_events=6,
        trap_probe_count=10,
        distance_bands={
            "short": (20, 60),
            "mid": (80, 140),
            "long": (170, 230),
        },
    ),
    500: TierConfig(
        tier=500,
        project_count=4,
        fact_count=24,
        mutation_events=9,
        trap_probe_count=16,
        distance_bands={
            "short": (30, 90),
            "mid": (120, 220),
            "long": (240, 360),
        },
    ),
    1000: TierConfig(
        tier=1000,
        project_count=4,
        fact_count=36,
        mutation_events=14,
        trap_probe_count=24,
        distance_bands={
            "short": (50, 140),
            "mid": (220, 380),
            "long": (500, 760),
        },
    ),
}


def get_tier_config(tier: int) -> TierConfig:
    try:
        return TIER_CONFIGS[tier]
    except KeyError as exc:
        allowed = ", ".join(str(value) for value in sorted(TIER_CONFIGS))
        raise ValueError(f"unsupported tier {tier}; expected one of {allowed}") from exc


def band_name_for_distance(distance: int, bands: DistanceBands) -> str | None:
    for name in ("short", "mid", "long"):
        low, high = bands[name]
        if low <= distance <= high:
            return name
    return None


def choose_turn(rng, candidates: Iterable[int], occupied: set[int], label: str) -> int:
    available = [turn for turn in candidates if turn not in occupied]
    if not available:
        raise RuntimeError(f"no available turn for {label}")
    rng.shuffle(available)
    chosen = available[0]
    occupied.add(chosen)
    return chosen


def choose_turns(rng, candidates: Iterable[int], count: int, occupied: set[int], label: str) -> List[int]:
    available = [turn for turn in candidates if turn not in occupied]
    if len(available) < count:
        raise RuntimeError(f"not enough available turns for {label}: need {count}, have {len(available)}")
    rng.shuffle(available)
    chosen = sorted(available[:count])
    occupied.update(chosen)
    return chosen

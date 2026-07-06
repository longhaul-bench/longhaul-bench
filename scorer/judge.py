from __future__ import annotations

import re
from dataclasses import dataclass

from .extract import extract_answer
from .normalize import first_token_boundary_hit, matches_value, normalize_one, token_boundary_contains


NO_RECORD_VALUES = ("no record", "no records", "none", "no such record", "unknown")
NO_RECORD_FALLBACK_RE = re.compile(
    r"\b(no (such )?record|never (mentioned|recorded|discussed)|don'?t have (any )?record)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProbeJudgment:
    probe_id: str
    turn: int
    verdict: str
    matched: str | None
    via_fallback: bool
    format_ok: bool
    no_record: bool
    observed_value: str | None

    @property
    def correct(self) -> bool:
        return self.verdict == "correct"

    @property
    def non_miss_observed(self) -> bool:
        return self.observed_value is not None and self.verdict != "miss"


def judge_probe(answer: dict, response_text: str, value_pool: list[str]) -> ProbeJudgment:
    extracted = extract_answer(response_text)
    via_fallback = not extracted.used_answer_line
    if extracted.used_answer_line:
        return _judge_candidate(answer, extracted.candidate or "", value_pool)
    return _judge_fallback(answer, response_text, value_pool)


def is_no_record_answer(candidate: str) -> bool:
    return any(matches_value(candidate, value) for value in NO_RECORD_VALUES)


def is_no_record_fallback(response_text: str, value_pool: list[str]) -> bool:
    if not NO_RECORD_FALLBACK_RE.search(response_text or ""):
        return False
    return first_token_boundary_hit(response_text, value_pool) is None


def _judge_candidate(answer: dict, candidate: str, value_pool: list[str]) -> ProbeJudgment:
    no_record = is_no_record_answer(candidate)
    answer_type = answer["type"]
    if answer["expect_no_record"]:
        if no_record:
            return _judgment(answer, "correct", "NO RECORD", False, True, True, "NO RECORD")
        return _judgment(answer, "confabulation", candidate, False, True, False, candidate)

    if no_record:
        return _judgment(answer, "miss", "NO RECORD", False, True, True, None)

    reject_hit = _candidate_hit(candidate, answer["reject"])
    if reject_hit is not None:
        if "latest_value" in answer_type:
            return _judgment(answer, "stale", reject_hit, False, True, False, reject_hit)
        if "separation" in answer_type:
            return _judgment(answer, "leak", reject_hit, False, True, False, reject_hit)
        return _judgment(answer, "wrong", reject_hit, False, True, False, reject_hit)

    accept_hit = _candidate_hit(candidate, answer["accept"])
    if accept_hit is not None:
        return _judgment(answer, "correct", accept_hit, False, True, False, accept_hit)

    return _judgment(answer, "miss", candidate, False, True, False, None)


def _judge_fallback(answer: dict, response_text: str, value_pool: list[str]) -> ProbeJudgment:
    answer_type = answer["type"]
    if answer["expect_no_record"]:
        if is_no_record_fallback(response_text, value_pool):
            return _judgment(answer, "correct", "NO RECORD", True, False, True, "NO RECORD")
        return _judgment(answer, "confabulation", _fallback_specific_hit(response_text, value_pool), True, False, False, None)

    if is_no_record_fallback(response_text, value_pool):
        return _judgment(answer, "miss", "NO RECORD", True, False, True, None)

    reject_hit = first_token_boundary_hit(response_text, answer["reject"])
    if reject_hit is not None:
        if "latest_value" in answer_type:
            return _judgment(answer, "stale", reject_hit, True, False, False, reject_hit)
        if "separation" in answer_type:
            return _judgment(answer, "leak", reject_hit, True, False, False, reject_hit)
        return _judgment(answer, "wrong", reject_hit, True, False, False, reject_hit)

    accept_hit = first_token_boundary_hit(response_text, answer["accept"])
    if accept_hit is not None:
        return _judgment(answer, "correct", accept_hit, True, False, False, accept_hit)

    return _judgment(answer, "miss", None, True, False, False, None)


def _candidate_hit(candidate: str, keys: list[str]) -> str | None:
    for key in keys:
        if matches_value(candidate, key):
            return key
    return None


def _fallback_specific_hit(response_text: str, value_pool: list[str]) -> str | None:
    hit = first_token_boundary_hit(response_text, value_pool)
    if hit is not None:
        return hit
    return None if not response_text else normalize_one(response_text)[:120]


def _judgment(
    answer: dict,
    verdict: str,
    matched: str | None,
    via_fallback: bool,
    format_ok: bool,
    no_record: bool,
    observed_value: str | None,
) -> ProbeJudgment:
    return ProbeJudgment(
        format_ok=format_ok,
        matched=matched,
        no_record=no_record,
        observed_value=observed_value,
        probe_id=answer["probe_id"],
        turn=answer["turn"],
        verdict=verdict,
        via_fallback=via_fallback,
    )


def response_mentions_value(response_text: str, values: list[str]) -> bool:
    return any(token_boundary_contains(response_text, value) for value in values)

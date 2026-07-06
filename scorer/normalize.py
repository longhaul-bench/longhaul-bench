from __future__ import annotations

import re
import unicodedata


DASH_CHARS = {
    "\u002d",
    "\u058a",
    "\u05be",
    "\u1400",
    "\u1806",
    "\u2010",
    "\u2011",
    "\u2012",
    "\u2013",
    "\u2014",
    "\u2015",
    "\u2212",
    "\u2e17",
    "\u2e1a",
    "\u2e3a",
    "\u2e3b",
    "\ufe58",
    "\ufe63",
    "\uff0d",
}

EDGE_STRIP_CHARS = "\"'`[](){}<>“”‘’.,;:!?"


def normalize_base(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold()
    value = "".join("-" if char in DASH_CHARS or char == "_" else char for char in value)
    value = re.sub(r"(?<=\d),(?=\d{3}\b)", "", value)
    return value


def normalize_forms(text: str) -> set[str]:
    value = normalize_base(text).strip()
    value = _strip_edges(value)
    hyphen_form = re.sub(r"\s+", "-", value)
    space_form = re.sub(r"\s+", " ", value)
    return {_normalize_number(_strip_edges(hyphen_form)), _normalize_number(_strip_edges(space_form))}


def normalize_one(text: str) -> str:
    forms = normalize_forms(text)
    if len(forms) == 1:
        return next(iter(forms))
    return sorted(forms)[0]


def matches_value(candidate: str, key: str) -> bool:
    return not normalize_forms(candidate).isdisjoint(normalize_forms(key))


def values_equivalent(left: str, right: str) -> bool:
    return matches_value(left, right)


def token_boundary_contains(haystack: str, needle: str) -> bool:
    needle_forms = normalize_forms(needle)
    haystack_forms = _fallback_haystack_forms(haystack)
    for hay in haystack_forms:
        for form in needle_forms:
            if not form:
                continue
            pattern = re.compile(r"(?<![0-9a-z])" + re.escape(form) + r"(?![0-9a-z])")
            if pattern.search(hay):
                return True
    return False


def first_token_boundary_hit(haystack: str, needles: list[str]) -> str | None:
    for needle in needles:
        if token_boundary_contains(haystack, needle):
            return needle
    return None


def _fallback_haystack_forms(text: str) -> set[str]:
    value = normalize_base(text)
    return {re.sub(r"\s+", "-", value), re.sub(r"\s+", " ", value)}


def _strip_edges(value: str) -> str:
    previous = None
    current = value
    while current != previous:
        previous = current
        current = current.strip().strip(EDGE_STRIP_CHARS).strip()
    return current


def _normalize_number(value: str) -> str:
    if re.fullmatch(r"[+-]?\d+\.0+", value):
        return value.split(".", 1)[0]
    return value

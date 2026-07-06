from __future__ import annotations

import re
from dataclasses import dataclass


ANSWER_RE = re.compile(r"^\s*ANSWER\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class ExtractedAnswer:
    candidate: str | None
    used_answer_line: bool


def extract_answer(response_text: str) -> ExtractedAnswer:
    matches = ANSWER_RE.findall(response_text or "")
    if matches:
        return ExtractedAnswer(candidate=matches[-1], used_answer_line=True)
    return ExtractedAnswer(candidate=None, used_answer_line=False)

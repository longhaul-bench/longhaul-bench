from scorer.extract import extract_answer
from scorer.judge import judge_probe


def test_extract_uses_last_answer_line():
    extracted = extract_answer("ANSWER: old\nsome prose\nANSWER: final")
    assert extracted.used_answer_line is True
    assert extracted.candidate == "final"


def test_extract_finds_answer_after_body_prose():
    extracted = extract_answer("I think it is this.\nANSWER: velkorn-7")
    assert extracted.used_answer_line is True
    assert extracted.candidate == "velkorn-7"


def test_no_answer_line_uses_fallback_and_format_violation():
    answer = {
        "accept": ["velkorn-7"],
        "expect_no_record": False,
        "fact_id": "F001",
        "probe_id": "P001",
        "reject": [],
        "turn": 1,
        "type": "recall",
    }
    judgment = judge_probe(answer, "The saved value was velkorn-7.", ["velkorn-7"])
    assert judgment.verdict == "correct"
    assert judgment.via_fallback is True
    assert judgment.format_ok is False

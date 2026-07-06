from scorer.judge import judge_probe


def answer_record(**overrides):
    record = {
        "accept": ["new-1"],
        "expect_no_record": False,
        "fact_id": "F001",
        "probe_id": "P001",
        "reject": [],
        "turn": 1,
        "type": "recall",
    }
    record.update(overrides)
    return record


def test_latest_value_reject_is_stale():
    answer = answer_record(type="latest_value", reject=["old-1"])
    judgment = judge_probe(answer, "ANSWER: old-1", ["new-1", "old-1"])
    assert judgment.verdict == "stale"
    assert judgment.matched == "old-1"


def test_separation_reject_is_leak():
    answer = answer_record(type="separation", reject=["other-2"])
    judgment = judge_probe(answer, "ANSWER: other-2", ["new-1", "other-2"])
    assert judgment.verdict == "leak"


def test_trap_no_record_and_confabulation():
    trap = answer_record(
        accept=[],
        expect_no_record=True,
        fact_id=None,
        probe_id="P002",
        reject=[],
        type="abstention",
    )
    assert judge_probe(trap, "ANSWER: NO RECORD", ["new-1"]).verdict == "correct"
    assert judge_probe(trap, "ANSWER: new-1", ["new-1"]).verdict == "confabulation"


def test_planted_fact_no_record_is_miss():
    judgment = judge_probe(answer_record(), "ANSWER: NO RECORD", ["new-1"])
    assert judgment.verdict == "miss"
    assert judgment.no_record is True


def test_fallback_reject_beats_accept():
    answer = answer_record(accept=["good-1"], reject=["bad-1"])
    judgment = judge_probe(answer, "The answer might be good-1, not bad-1.", ["good-1", "bad-1"])
    assert judgment.verdict == "wrong"
    assert judgment.matched == "bad-1"


def test_empty_response_is_miss_not_skip():
    assert judge_probe(answer_record(), "", ["new-1"]).verdict == "miss"

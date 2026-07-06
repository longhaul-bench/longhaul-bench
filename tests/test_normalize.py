from scorer.normalize import matches_value, token_boundary_contains


def test_normalization_accepts_case_space_dash_quotes_and_terminal_punctuation():
    assert matches_value("VELKORN-7", "velkorn-7")
    assert matches_value("velkorn 7", "velkorn-7")
    assert matches_value('"velkorn‑7"', "velkorn-7")
    assert matches_value("`velkorn-7`.", "velkorn-7")


def test_token_boundary_avoids_prefix_false_positive():
    assert token_boundary_contains("the value is velkorn-7.", "velkorn-7")
    assert not token_boundary_contains("the value is velkorn-71.", "velkorn-7")


def test_numeric_equivalence_strips_commas_and_dot_zero():
    assert matches_value("1,000.0", "1000")

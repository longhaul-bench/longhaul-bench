from generator.longhaul_gen import write_artifacts
from generator.validator import ValidationError, validate_run_dir, validate_uniformity


def test_validator_accepts_generated_run(tmp_path):
    out = tmp_path / "s42_t100"
    write_artifacts(seed=42, tier=100, out_dir=out)
    validate_run_dir(out)


def test_validator_rejects_tampered_answer_key(tmp_path):
    out = tmp_path / "s42_t100"
    write_artifacts(seed=42, tier=100, out_dir=out)
    path = out / "answer_key.jsonl"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"expect_no_record":false', '"expect_no_record":true', 1), encoding="utf-8", newline="\n")
    try:
        validate_run_dir(out)
    except ValidationError as exc:
        assert "sha256 mismatch" in str(exc) or "differs from deterministic regeneration" in str(exc)
    else:
        raise AssertionError("tampered answer_key was accepted")


def test_uniformity_accepts_fixed_seed_set():
    validate_uniformity([41, 42, 43], tier=100)

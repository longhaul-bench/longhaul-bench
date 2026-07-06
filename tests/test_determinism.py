from generator.longhaul_gen import build_artifacts, write_artifacts


def test_same_seed_tier_is_byte_identical(tmp_path):
    first = build_artifacts(seed=42, tier=100)
    second = build_artifacts(seed=42, tier=100)
    assert first == second

    out = tmp_path / "s42_t100"
    write_artifacts(seed=42, tier=100, out_dir=out)
    assert (out / "script.jsonl").read_bytes() == first["script.jsonl"]
    assert (out / "answer_key.jsonl").read_bytes() == first["answer_key.jsonl"]

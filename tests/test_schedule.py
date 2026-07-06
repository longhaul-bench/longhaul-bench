from generator.longhaul_gen import build_run
from generator.schedule import band_name_for_distance


def _non_exam_positions(run):
    return tuple(
        record["turn"]
        for record in run.answer_key
        if not record["type"].startswith("exam_")
    )


def test_seed_jitter_keeps_distribution_but_changes_positions():
    runs = [build_run(seed=seed, tier=100) for seed in (41, 42, 43)]
    script_counts = [run.manifest["counts"]["script"] for run in runs]
    answer_counts = [run.manifest["counts"]["answer_key"] for run in runs]
    assert script_counts[0] == script_counts[1] == script_counts[2]
    assert answer_counts[0] == answer_counts[1] == answer_counts[2]
    assert len({_non_exam_positions(run) for run in runs}) > 1


def test_probe_distances_are_inside_declared_bands():
    run = build_run(seed=42, tier=300)
    for record in run.answer_key:
        if record["distance"] is None or record["type"].startswith("exam_"):
            continue
        assert band_name_for_distance(record["distance"], run.config.distance_bands) is not None

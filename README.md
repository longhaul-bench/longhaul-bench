# LongHaul-Bench

Generate a lean control run: `python -m generator.longhaul_gen --seed 42 --tier 100 --out runs/s42_t100`
Generate a dense v0.4 run: `python -m generator.longhaul_gen --seed 42 --tier 100 --density dense --out runs/s42_t100_dense`
Validate a run: `python -m generator.validator runs/s42_t100`
The spec is `RFC-0001-longhaul-bench.md`; machine contracts live under `spec/`.

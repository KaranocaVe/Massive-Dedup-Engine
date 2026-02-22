# Local Scoring & Optimization

This folder provides a **local** scoring harness that follows the public spec
metrics / score aggregation, plus a synthetic dataset generator.

## Run

- Build / cache a synthetic dataset, then run coarse parameter search:
  - `./Analysis/.venv/bin/python -u -m Analysis.scoring.optimize --shuffle --jobs 64 --max-evals 200`

Artifacts are written under `Analysis/scoring_data/`.

Notes:
- The synthetic dataset is generated from local raw shards under `./data/`.
- It is **not** the official hidden “detection points”, but it matches the
  published metric thresholds and category behaviors (A–F).
- The local engine supports intra-run parallelism via `LocalConfig.jobs` (template cleaning, LSH signature build, and containment shingle sampling).
  - Default is `jobs=0` (use all cores). For single-run evaluation: `./Analysis/.venv/bin/python -u -m Analysis.scoring.eval_best --jobs 0`
  - For multi-process sweeps (e.g. `optimize --jobs 64`), keep `LocalConfig.jobs=1`
    to avoid nested parallelism / oversubscription.

Current best config key (see `Analysis/scoring_data/best_configs.json`):
- `big_synth_v11_best_contlen550` (fast; tuned on `synth_big` with `SYNTH_VERSION=11`, plus a real-data safety tweak for D).
- `big_synth_v11_best_contlen550_lsh_exact` (slower; enables exact Jaccard verification in LSH, and matches `silver_subset` exactly).

## Large silver (real data)

Build a **large** shardwise silver standard directly from local `./data/` shards
(intended for offline calibration / regression checks):

- `./Analysis/.venv/bin/python -u -m Analysis.scoring.silver_shardwise --workers 1 --jobs 0`

This writes per-shard kept doc_ids under `Analysis/scoring_data/silver_shardwise/`.

## Multi-seed evaluation

- Sequential (uses intra-run parallelism; can look single-core due to Python bottlenecks):
  - `./Analysis/.venv/bin/python -u -m Analysis.scoring.multi_seed_eval --keys big_synth_v11_best --seeds 42,43,44,45,46 --jobs 0`
- Parallel across seeds (recommended to keep CPUs busy):  
  - `./Analysis/.venv/bin/python -u -m Analysis.scoring.multi_seed_eval_parallel --keys big_synth_v11_best --seeds 42,43,44,45,46 --workers 32 --intra-jobs 1`

## Targeted LSH sweeps

If you enable signature verification (`lsh_sig_jaccard_min`) in the local engine,
you can sweep the best threshold efficiently:

- `./Analysis/.venv/bin/python -u -m Analysis.scoring.sweep_sigmin --start 0.77 --stop 0.81 --step 0.0025 --jobs 32`

## Bigger synthetic runs

Generate a larger synthetic set (30k-ish docs) and search configs:

- Build a larger raw pool cache once:
  - `./Analysis/.venv/bin/python -m Analysis.scoring.optimize --pool-cache Analysis/scoring_data/raw_pool_200k.parquet --pool-size 200000 --max-evals 1`
- Then run optimization on a bigger dataset cache:
  - `./Analysis/.venv/bin/python -u -m Analysis.scoring.optimize --pool-cache Analysis/scoring_data/raw_pool_200k.parquet --dataset-cache Analysis/scoring_data/synth_big.parquet --truth-cache Analysis/scoring_data/synth_big_truth.json --a-groups 200 --b-groups 20 --c-groups 200 --d-groups 200 --e-hosts 5000 --f-docs 20000 --shuffle --jobs 64 --max-evals 200 --out Analysis/scoring_data/opt_big_results.csv`

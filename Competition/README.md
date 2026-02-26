# Massive Dedup Engine - Competition

Submission logic lives in `Competition/dedup_starter.ipynb`.

## Environment variables (recommended)

MaxCompute:
- `MC_ACCESS_ID`, `MC_ACCESS_KEY`, `MC_PROJECT`, `MC_ENDPOINT`
- `MC_INPUT_TABLE` (default: `..._1g`)
- `MC_OUTPUT_TABLE` (debug ODPS table)

Optional (write to OSS external table for submission):
- `OSS_REGION`, `OSS_BUCKET`, `OSS_TABLE_PATH`
- `OSS_ACCESS_ID`, `OSS_ACCESS_KEY`
- `OSS_EXTERNAL_TABLE` (external table name)

## Main knobs

Tune directly in the notebook (or via env vars):
- `NUM_PERM` / `BAND_SIZE` / `MIN_BAND_VOTES` (A/B long-text near-dup; bigger votes = safer)
- `SHORT_EDIT_THRESHOLD` (C short-text edit-sim threshold; spec is 0.8)
- `TEMPLATE_SAMPLE_FRAC` / `TEMPLATE_MIN_COUNT_IN_SAMPLE` (E template removal strength)
- `BOILERPLATE_HEAD_SEGS` / `BOILERPLATE_TAIL_SEGS` (strip boilerplate-like segments near doc boundaries; helps A when templates are diverse/low-frequency)
- `CONTAINMENT_MIN_LEN` (only run D on docs >= this length; default 800)
- `SAMPLE_BITS` / `MAX_SHINGLE_DF` / `MIN_CHILD_SAMPLES` / `PARENT_TOP_K` / `PARENT_MIN_RATIO` (D containment candidate recall / cost / skew)
- `D_VERIFY_EXACT` / `D_CANDIDATE_RATIO` (D: candidate recall + exact containment verification)
- `ENABLE_CONTAINMENT` (set to `0/false/no` to disable D; default on)
- `CACHE_ENABLED` / `CACHE_REUSE` / `CACHE_PREFIX` / `CACHE_LIFECYCLE` / `CACHE_TAG` (cache each stage as ODPS tables; useful for resume-on-failure)
- `ALGO_VERSION` (included in cache key; notebook default auto-appends `Competition/dedup_engine.py` md5 so code changes don't accidentally reuse stale caches)

## Suggested defaults (local synth_big tuned)

These are conservative settings that keep A/B/C/D strong while protecting F (avoid over-merge):

- E templates: `TEMPLATE_SAMPLE_FRAC=0.02`, `TEMPLATE_MIN_COUNT_IN_SAMPLE=20`, `TEMPLATE_MAX=20000`
- C short: `SHORT_LEN=200`, `SHORT_EDIT_THRESHOLD=0.8`
- A/B long (MinHash LSH): `NUM_PERM=128`, `BAND_SIZE=4`, `MIN_BAND_VOTES=4`, `LSH_BUCKET_TOP_K=4`, `LONG_LEN_RATIO_MIN=0.0`
- D containment (safe + higher recall): `CONTAINMENT_MIN_LEN=800`, `SAMPLE_BITS=7` (1/128), `MAX_SHINGLE_DF=50`, `MIN_CHILD_SAMPLES=6`, `PARENT_TOP_K=10`, `CONTAINMENT_RATIO=0.9`, `PARENT_MIN_RATIO=1.05`, `D_VERIFY_EXACT=1`, `D_CANDIDATE_RATIO=0.8`

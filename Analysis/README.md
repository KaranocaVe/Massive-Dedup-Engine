# Massive Dedup Engine - Analysis

Local analysis environment for exploring the raw dataset before packaging solutions for the competition notebook.

## Quick start

- Run local prototype on a small sample (requires `Analysis/.venv`):
  - `./Analysis/.venv/bin/python Analysis/prototype_dedup.py --num-files 2 --docs-per-file 2000`

The prototype prints:
- Document length distribution
- Approximate dedup stats (LSH buckets / edges / components)
- A small precision sanity-check using the exact spec metrics on sampled candidate pairs

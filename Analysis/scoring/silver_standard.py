from __future__ import annotations

import argparse
import dataclasses
import json
import os
import random
import time
from pathlib import Path
from typing import Any

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared

try:
    import orjson as _orjson  # type: ignore
except Exception:  # pragma: no cover
    _orjson = None


def _load_jsonl_docs(path: Path, *, limit: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                if _orjson is not None:
                    obj = _orjson.loads(line)
                else:
                    obj = json.loads(line, strict=False)
            except Exception:
                continue
            doc_id = obj.get("doc_id")
            content = obj.get("content")
            if isinstance(doc_id, str) and isinstance(content, str):
                out.append({"doc_id": doc_id, "content": content})
                if limit and len(out) >= limit:
                    break
    return out


def _sample_files(data_dir: Path, *, num_files: int, seed: int) -> list[Path]:
    files = sorted(data_dir.glob("part-*.jsonl"))
    if not files:
        raise FileNotFoundError(f"no shards found under {data_dir}")
    rng = random.Random(seed)
    if num_files <= 0 or num_files >= len(files):
        return files
    picked = rng.sample(files, k=num_files)
    return sorted(picked)


def _load_cfg(path: Path, key: str) -> LocalConfig:
    raw = json.loads(path.read_text("utf-8"))
    if key not in raw:
        raise KeyError(f"config key not found: {key!r} (available: {sorted(raw.keys())})")
    cfg_raw = dict(raw[key])
    field_names = {f.name for f in dataclasses.fields(LocalConfig)}
    params = {k: v for k, v in cfg_raw.items() if k in field_names}
    return LocalConfig(**params)


def _strict_silver_cfg(seed: int, jobs: int) -> LocalConfig:
    """High-recall, spec-verified configuration to build a local silver standard.

    Notes:
    - LSH edges are verified by *exact* 5-gram Jaccard >= 0.8 (spec).
    - Containment removals are verified by *exact* 5-gram containment >= 0.9 (spec).
    - This is expensive; intended for offline calibration on subsets.
    """

    return LocalConfig(
        seed=int(seed),
        jobs=int(jobs),
        # Short texts: exact edit similarity (spec).
        short_len=200,
        short_key_dedup=True,
        short_edit_threshold=0.8,
        short_pairwise_max=50,
        # LSH: be permissive; exact verify will keep precision.
        num_perm=128,
        band_size=4,
        min_band_votes=1,
        lsh_sig_jaccard_min=0.0,
        lsh_sig_top_k=20,
        lsh_exact_jaccard_min=0.8,
        lsh_exact_jaccard_on_raw=False,
        # Containment: be permissive; exact verify will keep precision.
        containment_min_len=200,
        sample_bits=3,
        max_shingle_df=200,
        min_child_samples=2,
        parent_top_k=50,
        containment_ratio=0.85,
        containment_parent_min_ratio=1.0,
        containment_exact_min=0.9,
        containment_exact_on_raw=False,
    )


def _kept_set(out_df: pd.DataFrame) -> set[str]:
    return set(out_df["doc_id"].astype(str).tolist())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--num-files", type=int, default=1)
    ap.add_argument("--docs-per-file", type=int, default=200_000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/silver_subset.parquet")
    ap.add_argument("--prepared-cache", default="Analysis/scoring_data/silver_subset_prepared.parquet")
    ap.add_argument(
        "--silver-kept-cache",
        default="Analysis/scoring_data/silver_subset_silver_kept.txt",
        help="newline-separated doc_ids kept by the silver standard",
    )
    ap.add_argument("--algo-config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument("--algo-key", default="big_synth_v11_best")
    ap.add_argument("--jobs", type=int, default=0, help="intra-run parallelism (0=all cores)")
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    ds_cache = Path(args.dataset_cache)
    prep_cache = Path(args.prepared_cache)
    silver_kept_cache = Path(args.silver_kept_cache)

    rng = random.Random(int(args.seed))
    if args.no_cache or (not ds_cache.exists()):
        files = _sample_files(data_dir, num_files=int(args.num_files), seed=int(args.seed))
        t0 = time.time()
        rows: list[dict[str, str]] = []
        for fp in files:
            rows.extend(_load_jsonl_docs(fp, limit=int(args.docs_per_file)))
        rng.shuffle(rows)
        df_in = pd.DataFrame(rows)
        ds_cache.parent.mkdir(parents=True, exist_ok=True)
        df_in.to_parquet(ds_cache, index=False)
        print(f"dataset: {ds_cache} rows={len(df_in)} files={len(files)} ({time.time()-t0:.1f}s)", flush=True)
    else:
        df_in = pd.read_parquet(ds_cache)
        print(f"dataset: {ds_cache} rows={len(df_in)} (cached)", flush=True)

    jobs = int(args.jobs)
    if jobs <= 0:
        jobs = os.cpu_count() or 1

    if args.no_cache or (not prep_cache.exists()):
        t0 = time.time()
        prepared = prepare_df(df_in, cfg=LocalConfig(seed=int(args.seed), jobs=int(jobs)))
        prep_cache.parent.mkdir(parents=True, exist_ok=True)
        prepared.to_parquet(prep_cache, index=False)
        print(f"prepared: {prep_cache} rows={len(prepared)} ({time.time()-t0:.1f}s)", flush=True)
    else:
        prepared = pd.read_parquet(prep_cache)
        print(f"prepared: {prep_cache} rows={len(prepared)} (cached)", flush=True)

    algo_cfg = _load_cfg(Path(args.algo_config_json), key=str(args.algo_key))
    algo_cfg = dataclasses.replace(algo_cfg, seed=int(args.seed), jobs=int(jobs))
    silver_cfg = _strict_silver_cfg(seed=int(args.seed), jobs=int(jobs))

    # Silver run
    if (not args.no_cache) and silver_kept_cache.exists():
        silver_kept = {
            line.strip()
            for line in silver_kept_cache.read_text("utf-8", errors="replace").splitlines()
            if line.strip()
        }
        print(f"silver: kept={len(silver_kept)} (cached: {silver_kept_cache})", flush=True)
    else:
        t0 = time.time()
        silver_out = run_dedup_prepared(prepared, cfg=silver_cfg)
        silver_kept = _kept_set(silver_out)
        dt_silver = time.time() - t0
        silver_kept_cache.parent.mkdir(parents=True, exist_ok=True)
        silver_kept_cache.write_text("\n".join(sorted(silver_kept)), encoding="utf-8")
        print(f"silver: kept={len(silver_kept)} ({dt_silver:.1f}s) written={silver_kept_cache}", flush=True)

    # Algo run
    t0 = time.time()
    algo_out = run_dedup_prepared(prepared, cfg=algo_cfg)
    algo_kept = _kept_set(algo_out)
    dt_algo = time.time() - t0
    print(f"algo: kept={len(algo_kept)} ({dt_algo:.1f}s)", flush=True)

    # Compare
    fp_removed = len(silver_kept - algo_kept)  # silver kept, algo removed
    fn_removed = len(algo_kept - silver_kept)  # algo kept, silver removed
    inter = len(silver_kept & algo_kept)
    union = len(silver_kept | algo_kept)
    jacc = inter / union if union else 1.0

    print(
        "diff:",
        {
            "fp_removed": fp_removed,
            "fn_removed": fn_removed,
            "kept_jaccard": round(jacc, 6),
            "silver_kept": len(silver_kept),
            "algo_kept": len(algo_kept),
        },
        flush=True,
    )


if __name__ == "__main__":
    main()

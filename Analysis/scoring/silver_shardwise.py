from __future__ import annotations

import argparse
import dataclasses
import json
import os
import time
from pathlib import Path
from typing import Any

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared
from .mp_utils import make_nondaemon_pool

try:
    import orjson as _orjson  # type: ignore
except Exception:  # pragma: no cover
    _orjson = None


def _load_jsonl_docs(path: Path, *, limit: int) -> pd.DataFrame:
    doc_ids: list[str] = []
    contents: list[str] = []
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
                doc_ids.append(doc_id)
                contents.append(content)
                if limit and len(doc_ids) >= limit:
                    break
    return pd.DataFrame({"doc_id": doc_ids, "content": contents})


def _strict_silver_cfg(seed: int, jobs: int) -> LocalConfig:
    """High-recall, spec-verified configuration for building a local silver standard.

    Notes:
    - LSH edges are verified by exact 5-gram Jaccard >= 0.8 (spec).
    - Containment removals are verified by exact 5-gram containment >= 0.9 (spec).
    - Intended for offline calibration; may be slow.
    """

    return LocalConfig(
        seed=int(seed),
        jobs=int(jobs),
        # Short texts: exact edit similarity (spec).
        short_len=200,
        short_key_dedup=True,
        short_edit_threshold=0.8,
        short_pairwise_max=50,
        # LSH: permissive; exact verify keeps precision.
        num_perm=128,
        band_size=4,
        min_band_votes=1,
        lsh_sig_jaccard_min=0.0,
        lsh_sig_top_k=20,
        lsh_sig_perm_sketch=0,
        lsh_exact_jaccard_min=0.8,
        lsh_exact_jaccard_on_raw=False,
        lsh_simhash_max_hd=0,
        # Containment: permissive; exact verify keeps precision.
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


def _process_one(
    args_tuple: tuple[str, str, str, int, int, int, bool],
) -> dict[str, Any]:
    shard_path, out_dir, mode, limit, seed, jobs, overwrite = args_tuple
    fp = Path(shard_path)
    stem = fp.stem

    out_root = Path(out_dir)
    kept_path = out_root / "kept" / f"{stem}.parquet"
    stats_path = out_root / "stats" / f"{stem}.json"

    if kept_path.exists() and stats_path.exists() and not overwrite:
        return {"shard": stem, "skipped": True}

    t0 = time.time()
    print(f"[{stem}] load...", flush=True)
    df_in = _load_jsonl_docs(fp, limit=int(limit))
    n_in = int(len(df_in))
    t_load = time.time()

    print(f"[{stem}] prepare... rows={n_in}", flush=True)
    cfg_prep = LocalConfig(seed=int(seed), jobs=int(jobs))
    prepared = prepare_df(df_in, cfg=cfg_prep)
    n_prepared = int(len(prepared))
    t_prep = time.time()

    print(f"[{stem}] run... prepared={n_prepared}", flush=True)
    if mode == "silver":
        cfg_run = _strict_silver_cfg(seed=int(seed), jobs=int(jobs))
    else:
        raise ValueError(f"unknown mode: {mode!r}")

    out_df = run_dedup_prepared(prepared, cfg=cfg_run)
    n_kept = int(len(out_df))
    t_run = time.time()

    kept_path.parent.mkdir(parents=True, exist_ok=True)
    out_df[["doc_id"]].to_parquet(kept_path, index=False)

    stats = {
        "shard": stem,
        "path": str(fp),
        "mode": mode,
        "seed": int(seed),
        "jobs": int(jobs),
        "limit": int(limit),
        "n_in": n_in,
        "n_prepared": n_prepared,
        "n_kept": n_kept,
        "seconds": t_run - t0,
        "seconds_load": t_load - t0,
        "seconds_prepare": t_prep - t_load,
        "seconds_run": t_run - t_prep,
    }

    stats_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    print(f"[{stem}] done kept={n_kept}/{n_prepared} ({stats['seconds']:.1f}s)", flush=True)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--glob", default="part-*.jsonl")
    ap.add_argument("--out-dir", default="Analysis/scoring_data/silver_shardwise")
    ap.add_argument(
        "--limit-per-file",
        type=int,
        default=0,
        help="0 means read full shard; otherwise cap docs per shard (useful for quick smoke runs)",
    )
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="number of shards processed in parallel (each shard run uses --jobs intra-parallelism)",
    )
    ap.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="parallelism inside a single shard run (0=all cores). If workers>1, consider setting this small.",
    )
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--mode", default="silver", choices=["silver"])
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    files = sorted(data_dir.glob(args.glob))
    if not files:
        raise FileNotFoundError(f"no shards found under {data_dir} with glob={args.glob!r}")

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    cpu = os.cpu_count() or 1
    workers = int(args.workers)
    if workers <= 0:
        workers = 1
    workers = max(1, min(workers, cpu))

    jobs = int(args.jobs)
    if jobs <= 0:
        jobs = max(1, cpu // workers) if workers > 1 else cpu
    else:
        jobs = max(1, min(jobs, cpu))

    tasks = [
        (
            str(fp),
            str(out_root),
            str(args.mode),
            int(args.limit_per_file),
            int(args.seed),
            int(jobs),
            bool(args.overwrite),
        )
        for fp in files
    ]

    t0 = time.time()
    rows: list[dict[str, Any]] = []
    if workers == 1:
        for t in tasks:
            rows.append(_process_one(t))
    else:
        with make_nondaemon_pool(processes=workers) as pool:
            for st in pool.imap_unordered(_process_one, tasks, chunksize=1):
                rows.append(st)

    # Write summary
    summary_path = out_root / "summary.parquet"
    pd.DataFrame(rows).to_parquet(summary_path, index=False)
    print(f"written: {summary_path} ({time.time()-t0:.1f}s) shards={len(files)} workers={workers} jobs={jobs}", flush=True)


if __name__ == "__main__":
    main()

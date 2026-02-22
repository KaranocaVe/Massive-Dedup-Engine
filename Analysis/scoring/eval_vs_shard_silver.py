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


def _load_cfg(path: Path, key: str) -> LocalConfig:
    raw = json.loads(path.read_text("utf-8"))
    if key not in raw:
        raise KeyError(f"config key not found: {key!r} (available: {sorted(raw.keys())})")
    cfg_raw = dict(raw[key])
    field_names = {f.name for f in dataclasses.fields(LocalConfig)}
    params = {k: v for k, v in cfg_raw.items() if k in field_names}
    return LocalConfig(**params)


def _eval_one(args_tuple: tuple[str, str, str, str, int, int, int]) -> dict[str, Any]:
    shard_path, silver_dir, cfg_json, cfg_key, limit, seed, jobs = args_tuple
    fp = Path(shard_path)
    stem = fp.stem

    silver_path = Path(silver_dir) / "kept" / f"{stem}.parquet"
    if not silver_path.exists():
        raise FileNotFoundError(f"silver kept file missing for shard={stem}: {silver_path}")

    t0 = time.time()
    df_in = _load_jsonl_docs(fp, limit=int(limit))
    t_load = time.time()

    cfg = _load_cfg(Path(cfg_json), key=str(cfg_key))
    cfg = dataclasses.replace(cfg, seed=int(seed), jobs=int(jobs))

    prepared = prepare_df(df_in, cfg=cfg)
    t_prep = time.time()
    out_df = run_dedup_prepared(prepared, cfg=cfg)
    t_run = time.time()
    algo_kept = set(out_df["doc_id"].astype(str).tolist())

    silver_kept_df = pd.read_parquet(silver_path)
    silver_kept = set(silver_kept_df["doc_id"].astype(str).tolist())

    fp_removed = len(silver_kept - algo_kept)
    fn_removed = len(algo_kept - silver_kept)
    inter = len(silver_kept & algo_kept)
    union = len(silver_kept | algo_kept)
    jacc = inter / union if union else 1.0

    return {
        "shard": stem,
        "n_in": int(len(df_in)),
        "silver_kept": int(len(silver_kept)),
        "algo_kept": int(len(algo_kept)),
        "fp_removed": int(fp_removed),
        "fn_removed": int(fn_removed),
        "kept_jaccard": float(jacc),
        "seconds": float(t_run - t0),
        "seconds_load": float(t_load - t0),
        "seconds_prepare": float(t_prep - t_load),
        "seconds_run": float(t_run - t_prep),
        "cfg_key": str(cfg_key),
        "jobs": int(jobs),
        "seed": int(seed),
        "limit": int(limit),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--glob", default="part-*.jsonl")
    ap.add_argument("--silver-dir", default="Analysis/scoring_data/silver_shardwise")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument("--key", default="big_synth_v11_best_contlen550")
    ap.add_argument("--limit-per-file", type=int, default=0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--jobs", type=int, default=0, help="parallelism inside a single shard run (0=all cores)")
    ap.add_argument("--workers", type=int, default=1, help="parallel shards evaluation")
    ap.add_argument("--out", default="Analysis/scoring_data/eval_vs_shard_silver.parquet")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    files = sorted(data_dir.glob(args.glob))
    if not files:
        raise FileNotFoundError(f"no shards found under {data_dir} with glob={args.glob!r}")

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
            str(args.silver_dir),
            str(args.config_json),
            str(args.key),
            int(args.limit_per_file),
            int(args.seed),
            int(jobs),
        )
        for fp in files
    ]

    t0 = time.time()
    rows: list[dict[str, Any]] = []
    if workers == 1:
        for t in tasks:
            rows.append(_eval_one(t))
    else:
        with make_nondaemon_pool(processes=workers) as pool:
            for r in pool.imap_unordered(_eval_one, tasks, chunksize=1):
                rows.append(r)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values(["shard"]).to_parquet(out_path, index=False)
    print(f"written: {out_path} ({time.time()-t0:.1f}s) shards={len(files)}", flush=True)


if __name__ == "__main__":
    main()

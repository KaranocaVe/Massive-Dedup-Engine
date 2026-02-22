from __future__ import annotations

import argparse
import dataclasses
import gc
import json
import os
import random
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


def _sample_ids(ids: set[str], *, k: int, seed: int) -> list[str]:
    if k <= 0 or not ids:
        return []
    if len(ids) <= k:
        return sorted(ids)
    rng = random.Random(int(seed))
    arr = list(ids)
    rng.shuffle(arr)
    return sorted(arr[:k])


def _process_one(
    args_tuple: tuple[str, str, str, str, str, int, int, int, int, bool],
) -> dict[str, Any]:
    shard_path, silver_dir, cfg_json, cfg_key, out_dir, limit, seed, jobs, sample_k, overwrite = (
        args_tuple
    )
    fp = Path(shard_path)
    stem = fp.stem

    out_root = Path(out_dir)
    stats_path = out_root / "stats" / f"{stem}.json"
    if stats_path.exists() and not overwrite:
        return {"shard": stem, "skipped": True}

    silver_path = Path(silver_dir) / "kept" / f"{stem}.parquet"
    if not silver_path.exists():
        raise FileNotFoundError(f"silver kept file missing for shard={stem}: {silver_path}")

    t0 = time.time()
    print(f"[{stem}] load...", flush=True)
    df_in = _load_jsonl_docs(fp, limit=int(limit))
    n_in = int(len(df_in))
    in_ids = set(df_in["doc_id"].astype(str).tolist())
    t_load = time.time()

    cfg = _load_cfg(Path(cfg_json), key=str(cfg_key))
    cfg = dataclasses.replace(cfg, seed=int(seed), jobs=int(jobs))

    print(f"[{stem}] prepare... rows={n_in}", flush=True)
    prepared = prepare_df(df_in, cfg=cfg)
    # Free raw input ASAP; it can be large.
    del df_in
    gc.collect()
    n_prepared = int(len(prepared))
    t_prep = time.time()

    print(f"[{stem}] run... prepared={n_prepared}", flush=True)
    out_df = run_dedup_prepared(prepared, cfg=cfg)
    n_kept = int(len(out_df))
    t_run = time.time()

    algo_kept = set(out_df["doc_id"].astype(str).tolist())
    # Drop heavy frames early; only keep doc_id sets.
    del out_df
    del prepared
    gc.collect()
    silver_kept_df = pd.read_parquet(silver_path)
    silver_kept = set(silver_kept_df["doc_id"].astype(str).tolist()) & in_ids
    del silver_kept_df

    fp_removed_ids = silver_kept - algo_kept
    fn_removed_ids = algo_kept - silver_kept
    fp_removed = len(fp_removed_ids)
    fn_removed = len(fn_removed_ids)
    inter = len(silver_kept & algo_kept)
    union = len(silver_kept | algo_kept)
    jacc = inter / union if union else 1.0

    stats = {
        "shard": stem,
        "path": str(fp),
        "cfg_key": str(cfg_key),
        "seed": int(seed),
        "jobs": int(jobs),
        "limit": int(limit),
        "n_in": n_in,
        "n_prepared": n_prepared,
        "silver_kept": int(len(silver_kept)),
        "algo_kept": n_kept,
        "fp_removed": int(fp_removed),
        "fn_removed": int(fn_removed),
        "kept_jaccard": float(jacc),
        "sample_fp_doc_ids": _sample_ids(fp_removed_ids, k=int(sample_k), seed=int(seed) ^ 0xA53),
        "sample_fn_doc_ids": _sample_ids(fn_removed_ids, k=int(sample_k), seed=int(seed) ^ 0xC01),
        "seconds": float(t_run - t0),
        "seconds_load": float(t_load - t0),
        "seconds_prepare": float(t_prep - t_load),
        "seconds_run": float(t_run - t_prep),
    }

    stats_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    print(
        f"[{stem}] done jacc={jacc:.6f} fp={fp_removed} fn={fn_removed} ({stats['seconds']:.1f}s)",
        flush=True,
    )
    return stats


def _collect_stats(out_dir: Path) -> pd.DataFrame:
    stats_dir = out_dir / "stats"
    rows: list[dict[str, Any]] = []
    if stats_dir.exists():
        for fp in sorted(stats_dir.glob("part-*.json")):
            try:
                rows.append(json.loads(fp.read_text("utf-8")))
            except Exception:
                continue
    return pd.DataFrame(rows)


def _summarize(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {"rows": 0}
    inter = (df["silver_kept"] - df["fp_removed"]).astype("int64", copy=False)
    union = (df["silver_kept"] + df["algo_kept"] - inter).astype("int64", copy=False)
    return {
        "rows": int(len(df)),
        "n_in_sum": int(df["n_in"].sum()),
        "silver_kept_sum": int(df["silver_kept"].sum()),
        "algo_kept_sum": int(df["algo_kept"].sum()),
        "fp_removed_sum": int(df["fp_removed"].sum()),
        "fn_removed_sum": int(df["fn_removed"].sum()),
        "seconds_sum": float(df["seconds"].sum()),
        "kept_jaccard_global": float(inter.sum() / union.sum()) if int(union.sum()) else 1.0,
        "kept_jaccard_mean": float(df["kept_jaccard"].mean()),
        "kept_jaccard_min": float(df["kept_jaccard"].min()),
        "kept_jaccard_p01": float(df["kept_jaccard"].quantile(0.01)),
        "fp_rate_max": float((df["fp_removed"] / df["silver_kept"].clip(lower=1)).max()),
        "fn_rate_max": float((df["fn_removed"] / df["silver_kept"].clip(lower=1)).max()),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--glob", default="part-*.jsonl")
    ap.add_argument("--silver-dir", default="Analysis/scoring_data/silver_shardwise_full")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument("--key", default="big_synth_v11_best_contlen550")
    ap.add_argument("--limit-per-file", type=int, default=0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--jobs", type=int, default=0, help="parallelism inside a single shard run (0=all cores)")
    ap.add_argument("--workers", type=int, default=1, help="parallel shards evaluation")
    ap.add_argument("--sample-k", type=int, default=20, help="store up to k sample doc_ids for fp/fn per shard")
    ap.add_argument("--out-dir", default="Analysis/scoring_data/eval_vs_silver_shardwise")
    ap.add_argument("--overwrite", action="store_true")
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

    out_dir = Path(args.out_dir) / str(args.key)
    out_dir.mkdir(parents=True, exist_ok=True)

    tasks = [
        (
            str(fp),
            str(args.silver_dir),
            str(args.config_json),
            str(args.key),
            str(out_dir),
            int(args.limit_per_file),
            int(args.seed),
            int(jobs),
            int(args.sample_k),
            bool(args.overwrite),
        )
        for fp in files
    ]

    t0 = time.time()
    if workers == 1:
        for t in tasks:
            _process_one(t)
    else:
        with make_nondaemon_pool(processes=workers) as pool:
            for _ in pool.imap_unordered(_process_one, tasks, chunksize=1):
                pass

    df = _collect_stats(out_dir)
    summary = _summarize(df)
    summary["key"] = str(args.key)

    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not df.empty:
        df.sort_values(["shard"]).to_parquet(out_dir / "summary.parquet", index=False)

    print(
        f"[done] out={out_dir} shards={len(files)} workers={workers} jobs={jobs} ({time.time()-t0:.1f}s)",
        flush=True,
    )


if __name__ == "__main__":
    main()

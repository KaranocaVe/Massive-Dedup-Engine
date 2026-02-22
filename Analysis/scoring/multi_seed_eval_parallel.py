from __future__ import annotations

import argparse
import dataclasses
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared
from .spec_score import score_output
from .synth_dataset import SYNTH_VERSION, SynthConfig, generate_synth_dataset, sample_raw_pool


def _fmt(path_tmpl: str, *, seed: int) -> Path:
    if "{seed}" in path_tmpl:
        return Path(path_tmpl.format(seed=seed))
    return Path(path_tmpl)


def _load_cfgs(path: Path, keys: list[str] | None) -> dict[str, LocalConfig]:
    raw = json.loads(path.read_text("utf-8"))
    if keys:
        missing = [k for k in keys if k not in raw]
        if missing:
            raise KeyError(
                f"missing keys in config json: {missing} (available: {sorted(raw.keys())})"
            )
        raw = {k: raw[k] for k in keys}

    field_names = {f.name for f in dataclasses.fields(LocalConfig)}
    out: dict[str, LocalConfig] = {}
    for k, v in raw.items():
        if not isinstance(v, dict):
            continue
        params = {kk: vv for kk, vv in v.items() if kk in field_names}
        out[k] = LocalConfig(**params)
    if not out:
        raise ValueError("no valid configs loaded")
    return out


def _eval_one_seed(args_tuple) -> list[dict]:
    (
        seed,
        data_dir,
        pool_cache_tmpl,
        pool_size,
        ds_cache_tmpl,
        truth_cache_tmpl,
        synth_cfg_dict,
        cfgs_dict,
        intra_jobs,
    ) = args_tuple

    seed = int(seed)
    synth_cfg = SynthConfig(**synth_cfg_dict)
    expected_cfg = dataclasses.asdict(synth_cfg)

    pool_cache = _fmt(pool_cache_tmpl, seed=seed)
    pool = sample_raw_pool(
        Path(data_dir),
        pool_size=int(pool_size),
        seed=seed,
        cache_path=pool_cache,
    )

    ds_cache = _fmt(ds_cache_tmpl, seed=seed)
    truth_cache = _fmt(truth_cache_tmpl, seed=seed)

    regen = True
    if ds_cache.exists() and truth_cache.exists():
        truth = json.loads(truth_cache.read_text("utf-8"))
        if (
            truth.get("version") == SYNTH_VERSION
            and truth.get("config") == expected_cfg
            and truth.get("seed") == seed
        ):
            df_in = pd.read_parquet(ds_cache)
            regen = False

    if regen:
        df_in, truth = generate_synth_dataset(pool, seed=seed, cfg=synth_cfg)
        ds_cache.parent.mkdir(parents=True, exist_ok=True)
        df_in.to_parquet(ds_cache, index=False)
        truth_cache.write_text(json.dumps(truth, ensure_ascii=False), encoding="utf-8")

    # Prepare once per seed (template cleaning + exact hash dedup + short keys).
    base_cfg = LocalConfig(seed=seed, jobs=int(intra_jobs))
    prepared = prepare_df(df_in, cfg=base_cfg)

    out_rows: list[dict] = []
    for name, cfg_raw in cfgs_dict.items():
        cfg = LocalConfig(**cfg_raw)
        cfg_run = dataclasses.replace(cfg, seed=seed, jobs=int(intra_jobs))
        t1 = time.time()
        out_df = run_dedup_prepared(prepared, cfg=cfg_run)
        rows = (
            out_df[["doc_id", "content_clean"]]
            .rename(columns={"content_clean": "content"})
            .to_dict("records")
        )
        breakdown = score_output(truth, rows)
        out_rows.append(
            {
                "seed": seed,
                "config": name,
                **{
                    "final": breakdown.final_score,
                    "s_a": breakdown.s_a,
                    "s_b": breakdown.s_b,
                    "s_c": breakdown.s_c,
                    "s_d": breakdown.s_d,
                    "s_e": breakdown.s_e,
                    "s_f": breakdown.s_f,
                },
                "seconds": time.time() - t1,
            }
        )

    return out_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument(
        "--pool-cache",
        default="Analysis/scoring_data/raw_pool_200k_seed{seed}.parquet",
    )
    ap.add_argument("--pool-size", type=int, default=200_000)
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/synth_big_seed{seed}.parquet")
    ap.add_argument(
        "--truth-cache",
        default="Analysis/scoring_data/synth_big_truth_seed{seed}.json",
    )
    ap.add_argument("--seeds", default="42,43,44,45,46")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument("--keys", default="", help="comma-separated config keys to evaluate (default: all)")
    ap.add_argument(
        "--workers",
        type=int,
        default=0,
        help="parallel seeds in a pool (0=cpu count)",
    )
    ap.add_argument(
        "--intra-jobs",
        type=int,
        default=1,
        help="parallelism inside a single seed run (recommend 1 to avoid oversubscription)",
    )
    ap.add_argument("--out", default="Analysis/scoring_data/multi_seed_eval_parallel.csv")

    # Synthetic dataset size knobs
    ap.add_argument("--a-groups", type=int, default=200)
    ap.add_argument("--b-groups", type=int, default=20)
    ap.add_argument("--c-groups", type=int, default=200)
    ap.add_argument("--d-groups", type=int, default=200)
    ap.add_argument("--e-hosts", type=int, default=5000)
    ap.add_argument("--f-docs", type=int, default=20000)
    args = ap.parse_args()

    seeds = [int(s.strip()) for s in args.seeds.split(",") if s.strip()]
    if not seeds:
        raise SystemExit("no seeds provided")

    cfg_keys = [s.strip() for s in args.keys.split(",") if s.strip()] or None
    cfgs = _load_cfgs(Path(args.config_json), cfg_keys)

    synth_cfg = SynthConfig(
        a_groups=int(args.a_groups),
        b_groups=int(args.b_groups),
        c_groups=int(args.c_groups),
        d_groups=int(args.d_groups),
        e_hosts=int(args.e_hosts),
        f_docs=int(args.f_docs),
    )
    synth_cfg_dict = asdict(synth_cfg)
    cfgs_dict = {k: asdict(v) for k, v in cfgs.items()}

    workers = int(args.workers)
    if workers <= 0:
        workers = os.cpu_count() or 1
    workers = max(1, min(workers, os.cpu_count() or 1))

    t0 = time.time()
    tasks = [
        (
            seed,
            args.data_dir,
            args.pool_cache,
            int(args.pool_size),
            args.dataset_cache,
            args.truth_cache,
            synth_cfg_dict,
            cfgs_dict,
            int(args.intra_jobs),
        )
        for seed in seeds
    ]

    rows: list[dict] = []
    if workers == 1 or len(tasks) == 1:
        for t in tasks:
            rows.extend(_eval_one_seed(t))
    else:
        import multiprocessing as mp

        ctx = mp.get_context("fork")
        with ctx.Pool(processes=workers) as pool:
            for out_rows in pool.imap_unordered(_eval_one_seed, tasks, chunksize=1):
                rows.extend(out_rows)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values(["config", "seed"]).to_csv(out_path, index=False)
    print(f"written: {out_path} (total {time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONHASHSEED", "0")
    main()


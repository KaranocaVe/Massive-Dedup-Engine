from __future__ import annotations

import argparse
import dataclasses
import json
import os
import time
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
            raise KeyError(f"missing keys in config json: {missing} (available: {sorted(raw.keys())})")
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--pool-cache", default="Analysis/scoring_data/raw_pool_200k_seed{seed}.parquet")
    ap.add_argument("--pool-size", type=int, default=200_000)
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/synth_big_seed{seed}.parquet")
    ap.add_argument("--truth-cache", default="Analysis/scoring_data/synth_big_truth_seed{seed}.json")
    ap.add_argument("--seeds", default="42,43,44,45,46")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument("--keys", default="", help="comma-separated config keys to evaluate (default: all)")
    ap.add_argument("--jobs", type=int, default=0, help="intra-run parallelism per seed (0=all cores)")
    ap.add_argument("--out", default="Analysis/scoring_data/multi_seed_eval.csv")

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
    data_dir = Path(args.data_dir)

    synth_cfg = SynthConfig(
        a_groups=int(args.a_groups),
        b_groups=int(args.b_groups),
        c_groups=int(args.c_groups),
        d_groups=int(args.d_groups),
        e_hosts=int(args.e_hosts),
        f_docs=int(args.f_docs),
    )
    expected_cfg = dataclasses.asdict(synth_cfg)

    rows: list[dict] = []
    t0 = time.time()

    for seed in seeds:
        pool_cache = _fmt(args.pool_cache, seed=seed)
        pool = sample_raw_pool(
            data_dir,
            pool_size=int(args.pool_size),
            seed=int(seed),
            cache_path=pool_cache,
        )

        ds_cache = _fmt(args.dataset_cache, seed=seed)
        truth_cache = _fmt(args.truth_cache, seed=seed)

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

        # Prepare once per seed (template cleaning + exact-hash dedup + short keys).
        base_cfg = LocalConfig(seed=seed, jobs=int(args.jobs))
        prepared = prepare_df(df_in, cfg=base_cfg)

        for name, cfg in cfgs.items():
            cfg_run = dataclasses.replace(cfg, seed=seed, jobs=int(args.jobs))
            t1 = time.time()
            out_df = run_dedup_prepared(prepared, cfg=cfg_run)
            out_rows = (
                out_df[["doc_id", "content_clean"]]
                .rename(columns={"content_clean": "content"})
                .to_dict("records")
            )
            breakdown = score_output(truth, out_rows)
            dt = time.time() - t1

            rows.append(
                {
                    "seed": seed,
                    "config": name,
                    "final": breakdown.final_score,
                    "s_a": breakdown.s_a,
                    "s_b": breakdown.s_b,
                    "s_c": breakdown.s_c,
                    "s_d": breakdown.s_d,
                    "s_e": breakdown.s_e,
                    "s_f": breakdown.s_f,
                    "seconds": dt,
                }
            )
            print(
                f"[seed={seed}] {name}: final={breakdown.final_score:6.2f} "
                f"F={breakdown.s_f:.3f} A={breakdown.s_a:.3f} B={breakdown.s_b:.3f} "
                f"C={breakdown.s_c:.3f} D={breakdown.s_d:.3f} E={breakdown.s_e:.3f} "
                f"({dt:.1f}s)",
                flush=True,
            )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values(["config", "seed"]).to_csv(out_path, index=False)
    print(f"written: {out_path} (total {time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    # Make forked multiprocessing more predictable on Linux.
    os.environ.setdefault("PYTHONHASHSEED", "0")
    main()


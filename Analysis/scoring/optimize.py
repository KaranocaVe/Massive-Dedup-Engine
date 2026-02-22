from __future__ import annotations

import argparse
import dataclasses
import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared
from .spec_score import score_output
from .synth_dataset import SYNTH_VERSION, SynthConfig, generate_synth_dataset, sample_raw_pool


def iter_configs(base: LocalConfig):
    # Coarse search space (multi-round friendly).
    for min_votes in [4, 6, 8, 10]:
        for num_perm, band_size in [(64, 4), (128, 4), (128, 8)]:
            for sig_min in [0.0, 0.75, 0.8, 0.825]:
                for sig_top_k in [1, 5]:
                    for sample_bits in [2, 3, 4, 5, 6, 7]:
                        for parent_top_k in [3, 10, 50, 200]:
                            for min_child_samples in [2, 5, 8]:
                                for max_shingle_df in [50, 100, 200]:
                                    for containment_ratio in [0.9, 0.92, 0.95]:
                                        for parent_min_ratio in [1.0, 1.2, 2.0]:
                                            yield LocalConfig(
                                                template_sample_frac=base.template_sample_frac,
                                                template_min_count=base.template_min_count,
                                                template_max=base.template_max,
                                                line_min_len=base.line_min_len,
                                                line_max_len=base.line_max_len,
                                                short_len=base.short_len,
                                                short_key_dedup=base.short_key_dedup,
                                                short_edit_threshold=base.short_edit_threshold,
                                                short_pairwise_max=base.short_pairwise_max,
                                                num_perm=num_perm,
                                                band_size=band_size,
                                                min_band_votes=min_votes,
                                                lsh_sig_jaccard_min=sig_min,
                                                lsh_sig_top_k=sig_top_k,
                                                seed=base.seed,
                                                max_chars=base.max_chars,
                                                # Avoid nested parallelism (outer sweep uses multiprocessing).
                                                jobs=1,
                                                containment_min_len=base.containment_min_len,
                                                sample_bits=sample_bits,
                                                max_shingle_df=max_shingle_df,
                                                min_child_samples=min_child_samples,
                                                parent_top_k=parent_top_k,
                                                containment_ratio=containment_ratio,
                                                containment_parent_min_ratio=parent_min_ratio,
                                            )


_G_PREPARED: pd.DataFrame | None = None
_G_TRUTH: dict | None = None


def _eval_one(cfg: LocalConfig) -> dict:
    if _G_PREPARED is None or _G_TRUTH is None:  # pragma: no cover
        raise RuntimeError("worker globals not initialized")
    out_df = run_dedup_prepared(_G_PREPARED, cfg=cfg)
    out_rows = (
        out_df[["doc_id", "content_clean"]]
        .rename(columns={"content_clean": "content"})
        .to_dict("records")
    )
    breakdown = score_output(_G_TRUTH, out_rows)
    return {
        **asdict(cfg),
        "final": breakdown.final_score,
        "s_a": breakdown.s_a,
        "s_b": breakdown.s_b,
        "s_c": breakdown.s_c,
        "s_d": breakdown.s_d,
        "s_e": breakdown.s_e,
        "s_f": breakdown.s_f,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--pool-cache", default="Analysis/scoring_data/raw_pool.parquet")
    ap.add_argument("--pool-size", type=int, default=120_000)
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/synth.parquet")
    ap.add_argument("--truth-cache", default="Analysis/scoring_data/synth_truth.json")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="Analysis/scoring_data/opt_results.csv")
    ap.add_argument("--a-groups", type=int, default=200)
    ap.add_argument("--b-groups", type=int, default=20)
    ap.add_argument("--c-groups", type=int, default=200)
    ap.add_argument("--d-groups", type=int, default=200)
    ap.add_argument("--e-hosts", type=int, default=5000)
    ap.add_argument("--f-docs", type=int, default=20000)
    ap.add_argument("--max-evals", type=int, default=0, help="0 means no limit")
    ap.add_argument("--jobs", type=int, default=0, help="0 means use all cores")
    ap.add_argument("--shuffle", action="store_true", help="shuffle config order")
    ap.add_argument("--progress-every", type=int, default=10)
    ap.add_argument(
        "--checkpoint-every",
        type=int,
        default=50,
        help="write partial CSV every N evals (0 disables)",
    )
    ap.add_argument(
        "--best-json",
        default="",
        help="if set, write the current best config+score as JSON on updates",
    )
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    pool_cache = Path(args.pool_cache)
    pool = sample_raw_pool(
        data_dir, pool_size=args.pool_size, seed=args.seed, cache_path=pool_cache
    )

    ds_cache = Path(args.dataset_cache)
    truth_cache = Path(args.truth_cache)
    synth_cfg = SynthConfig(
        a_groups=args.a_groups,
        b_groups=args.b_groups,
        c_groups=args.c_groups,
        d_groups=args.d_groups,
        e_hosts=args.e_hosts,
        f_docs=args.f_docs,
    )
    expected_cfg = dataclasses.asdict(synth_cfg)

    regen = True
    if ds_cache.exists() and truth_cache.exists():
        truth = json.loads(truth_cache.read_text("utf-8"))
        if (
            truth.get("version") == SYNTH_VERSION
            and truth.get("config") == expected_cfg
            and truth.get("seed") == args.seed
        ):
            df_in = pd.read_parquet(ds_cache)
            regen = False

    if regen:
        df_in, truth = generate_synth_dataset(pool, seed=args.seed, cfg=synth_cfg)
        ds_cache.parent.mkdir(parents=True, exist_ok=True)
        df_in.to_parquet(ds_cache, index=False)
        truth_cache.write_text(json.dumps(truth, ensure_ascii=False), encoding="utf-8")

    base_cfg = LocalConfig(seed=args.seed)
    prepared = prepare_df(df_in, cfg=base_cfg)

    cfgs = list(iter_configs(base_cfg))
    if args.shuffle:
        rng = random.Random(args.seed)
        rng.shuffle(cfgs)
    if args.max_evals:
        cfgs = cfgs[: args.max_evals]

    jobs = int(args.jobs)
    if jobs <= 0:
        jobs = os.cpu_count() or 1

    global _G_PREPARED, _G_TRUTH
    _G_PREPARED = prepared
    _G_TRUTH = truth

    rows: list[dict] = []
    best_final = -1.0
    best_row: dict | None = None
    best_json_path = Path(args.best_json) if args.best_json else None

    t0 = time.time()
    progress_every = max(1, int(args.progress_every))
    checkpoint_every = max(0, int(args.checkpoint_every))

    if jobs == 1:
        for i, cfg in enumerate(cfgs, start=1):
            row = _eval_one(cfg)
            rows.append(row)
            if row["final"] > best_final:
                best_final = float(row["final"])
                best_row = row
                print(
                    "NEW BEST:",
                    {
                        "final": best_final,
                        "F": row["s_f"],
                        "A": row["s_a"],
                        "B": row["s_b"],
                        "C": row["s_c"],
                        "D": row["s_d"],
                        "E": row["s_e"],
                        "num_perm": row["num_perm"],
                        "band_size": row["band_size"],
                        "min_band_votes": row["min_band_votes"],
                        "lsh_sig_jaccard_min": row.get("lsh_sig_jaccard_min", 0.0),
                        "lsh_sig_top_k": row.get("lsh_sig_top_k", 1),
                        "sample_bits": row["sample_bits"],
                        "max_shingle_df": row["max_shingle_df"],
                        "min_child_samples": row["min_child_samples"],
                        "parent_top_k": row["parent_top_k"],
                        "containment_ratio": row.get("containment_ratio", 0.9),
                        "containment_parent_min_ratio": row.get("containment_parent_min_ratio", 1.0),
                    },
                    flush=True,
                )
                if best_json_path is not None:
                    best_json_path.parent.mkdir(parents=True, exist_ok=True)
                    best_json_path.write_text(json.dumps(best_row, ensure_ascii=False), encoding="utf-8")
            if i % progress_every == 0 or i == 1:
                dt = time.time() - t0
                msg = (
                    f"[{i}/{len(cfgs)}] best={best_final:6.2f} "
                    f"last={row['final']:6.2f} F={row['s_f']:.3f} "
                    f"A={row['s_a']:.3f} B={row['s_b']:.3f} C={row['s_c']:.3f} "
                    f"D={row['s_d']:.3f} E={row['s_e']:.3f} "
                    f"({dt:.1f}s)"
                )
                print(msg, flush=True)
            if checkpoint_every and i % checkpoint_every == 0:
                out_path = Path(args.out)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                pd.DataFrame(rows).sort_values("final", ascending=False).to_csv(out_path, index=False)
                print(f"checkpoint: {out_path} ({i} rows)", flush=True)
    else:
        import multiprocessing as mp

        ctx = mp.get_context("fork")
        with ctx.Pool(processes=jobs) as pool:
            for i, row in enumerate(pool.imap_unordered(_eval_one, cfgs, chunksize=1), start=1):
                rows.append(row)
                if row["final"] > best_final:
                    best_final = float(row["final"])
                    best_row = row
                    print(
                        "NEW BEST:",
                        {
                            "final": best_final,
                            "F": row["s_f"],
                            "A": row["s_a"],
                            "B": row["s_b"],
                            "C": row["s_c"],
                            "D": row["s_d"],
                            "E": row["s_e"],
                            "num_perm": row["num_perm"],
                            "band_size": row["band_size"],
                            "min_band_votes": row["min_band_votes"],
                            "lsh_sig_jaccard_min": row.get("lsh_sig_jaccard_min", 0.0),
                            "lsh_sig_top_k": row.get("lsh_sig_top_k", 1),
                            "sample_bits": row["sample_bits"],
                            "max_shingle_df": row["max_shingle_df"],
                            "min_child_samples": row["min_child_samples"],
                            "parent_top_k": row["parent_top_k"],
                            "containment_ratio": row.get("containment_ratio", 0.9),
                            "containment_parent_min_ratio": row.get("containment_parent_min_ratio", 1.0),
                        },
                        flush=True,
                    )
                    if best_json_path is not None:
                        best_json_path.parent.mkdir(parents=True, exist_ok=True)
                        best_json_path.write_text(
                            json.dumps(best_row, ensure_ascii=False), encoding="utf-8"
                        )
                if i % progress_every == 0 or i == 1:
                    dt = time.time() - t0
                    msg = (
                        f"[{i}/{len(cfgs)}] best={best_final:6.2f} "
                        f"last={row['final']:6.2f} F={row['s_f']:.3f} "
                        f"A={row['s_a']:.3f} B={row['s_b']:.3f} C={row['s_c']:.3f} "
                        f"D={row['s_d']:.3f} E={row['s_e']:.3f} "
                        f"({dt:.1f}s)"
                    )
                    print(msg, flush=True)
                if checkpoint_every and i % checkpoint_every == 0:
                    out_path = Path(args.out)
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    pd.DataFrame(rows).sort_values("final", ascending=False).to_csv(out_path, index=False)
                    print(f"checkpoint: {out_path} ({i} rows)", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values("final", ascending=False).to_csv(out_path, index=False)
    if best_row is not None:
        print("best:", {k: best_row[k] for k in ["final", "s_a", "s_b", "s_c", "s_d", "s_e", "s_f"]}, flush=True)
    print("written:", out_path)


if __name__ == "__main__":
    main()

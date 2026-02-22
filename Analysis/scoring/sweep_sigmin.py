from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared
from .spec_score import score_output

_G_PREPARED: pd.DataFrame | None = None
_G_TRUTH: dict | None = None


def _eval_one(sig_min: float) -> dict:
    if _G_PREPARED is None or _G_TRUTH is None:  # pragma: no cover
        raise RuntimeError("worker globals not initialized")

    cfg = LocalConfig(
        # Keep prepare_df settings constant (already applied in _G_PREPARED).
        seed=42,
        # Avoid nested parallelism (outer sweep uses multiprocessing).
        jobs=1,
        short_len=200,
        short_key_dedup=True,
        short_edit_threshold=0.8,
        short_pairwise_max=50,
        # LSH
        num_perm=128,
        band_size=4,
        min_band_votes=8,
        lsh_sig_jaccard_min=float(sig_min),
        lsh_sig_top_k=1,
        max_chars=200_000,
        # Containment
        containment_min_len=200,
        sample_bits=3,
        max_shingle_df=200,
        min_child_samples=2,
        parent_top_k=200,
        containment_ratio=0.9,
        containment_parent_min_ratio=1.2,
    )

    out_df = run_dedup_prepared(_G_PREPARED, cfg=cfg)
    out_rows = (
        out_df[["doc_id", "content_clean"]]
        .rename(columns={"content_clean": "content"})
        .to_dict("records")
    )
    breakdown = score_output(_G_TRUTH, out_rows)
    return {
        **asdict(cfg),
        "sig_min": float(sig_min),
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
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/synth_big.parquet")
    ap.add_argument("--truth-cache", default="Analysis/scoring_data/synth_big_truth.json")
    ap.add_argument("--start", type=float, default=0.75)
    ap.add_argument("--stop", type=float, default=0.81)
    ap.add_argument("--step", type=float, default=0.0025)
    ap.add_argument("--jobs", type=int, default=0, help="0 means use all cores")
    ap.add_argument("--out", default="Analysis/scoring_data/sweep_sigmin.csv")
    args = ap.parse_args()

    df_in = pd.read_parquet(Path(args.dataset_cache))
    truth = json.loads(Path(args.truth_cache).read_text("utf-8"))

    # Prepare once (template cleaning + exact hash dedup + short keys).
    prepared = prepare_df(df_in, cfg=LocalConfig(seed=42))

    vals: list[float] = []
    v = float(args.start)
    stop = float(args.stop)
    step = float(args.step)
    while v <= stop + 1e-12:
        vals.append(round(v, 6))
        v += step

    jobs = int(args.jobs)
    if jobs <= 0:
        jobs = os.cpu_count() or 1

    global _G_PREPARED, _G_TRUTH
    _G_PREPARED = prepared
    _G_TRUTH = truth

    t0 = time.time()
    rows: list[dict] = []
    best_final = -1.0
    best_row: dict | None = None

    if jobs == 1:
        for i, sig_min in enumerate(vals, start=1):
            row = _eval_one(sig_min)
            rows.append(row)
            if row["final"] > best_final:
                best_final = float(row["final"])
                best_row = row
            dt = time.time() - t0
            print(f"[{i}/{len(vals)}] sig_min={sig_min:.4f} final={row['final']:.4f} (best={best_final:.4f}) ({dt:.1f}s)", flush=True)
    else:
        import multiprocessing as mp

        ctx = mp.get_context("fork")
        with ctx.Pool(processes=jobs) as pool:
            for i, row in enumerate(pool.imap_unordered(_eval_one, vals, chunksize=1), start=1):
                rows.append(row)
                if row["final"] > best_final:
                    best_final = float(row["final"])
                    best_row = row
                dt = time.time() - t0
                print(f"[{i}/{len(vals)}] sig_min={row['sig_min']:.4f} final={row['final']:.4f} (best={best_final:.4f}) ({dt:.1f}s)", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).sort_values("final", ascending=False).to_csv(out_path, index=False)
    if best_row is not None:
        print("best:", {k: best_row[k] for k in ["sig_min", "final", "s_a", "s_b", "s_c", "s_d", "s_e", "s_f"]}, flush=True)
    print("written:", out_path, flush=True)


if __name__ == "__main__":
    main()

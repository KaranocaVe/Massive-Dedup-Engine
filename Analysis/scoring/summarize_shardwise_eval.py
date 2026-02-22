from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd


def _collect(stats_dir: Path) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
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
    ap.add_argument(
        "--dir",
        default="Analysis/scoring_data/eval_vs_silver_shardwise_full/big_synth_v11_best_contlen550",
        help="evaluation key directory (contains stats/)",
    )
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--write", action="store_true", help="write summary_partial.json next to stats/")
    args = ap.parse_args()

    root = Path(args.dir)
    stats_dir = root / "stats"
    if not stats_dir.exists():
        raise FileNotFoundError(f"stats dir not found: {stats_dir}")

    df = _collect(stats_dir)
    summary = _summarize(df)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)

    top = int(args.top)
    if top > 0 and not df.empty:
        cols = ["shard", "fp_removed", "fn_removed", "kept_jaccard", "seconds"]
        print("\n[top fp_removed]", flush=True)
        print(df.sort_values(["fp_removed", "fn_removed"], ascending=False)[cols].head(top).to_string(index=False))
        print("\n[top fn_removed]", flush=True)
        print(df.sort_values(["fn_removed", "fp_removed"], ascending=False)[cols].head(top).to_string(index=False))

    if bool(args.write):
        (root / "summary_partial.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    main()


from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd


def _count_shards(data_dir: Path, glob_pat: str) -> int:
    return len(list(data_dir.glob(glob_pat)))


def _count_done(silver_dir: Path) -> int:
    stats_dir = silver_dir / "stats"
    if not stats_dir.exists():
        return 0
    return len(list(stats_dir.glob("part-*.json")))


def wait_for_silver(
    *,
    data_dir: Path,
    glob_pat: str,
    silver_dir: Path,
    poll_seconds: int,
) -> None:
    total = _count_shards(data_dir, glob_pat)
    if total <= 0:
        raise FileNotFoundError(f"no shards found under {data_dir} with glob={glob_pat!r}")

    while True:
        done = _count_done(silver_dir)
        print(
            f"[wait] silver progress: {done}/{total} shards ({done/total:.2%})",
            flush=True,
        )
        if done >= total:
            return
        time.sleep(max(10, int(poll_seconds)))


def _eval_one_key(
    *,
    data_dir: Path,
    glob_pat: str,
    silver_dir: Path,
    config_json: Path,
    key: str,
    workers: int,
    jobs: int,
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-u",
        "-m",
        "Analysis.scoring.eval_vs_shard_silver",
        "--data-dir",
        str(data_dir),
        "--glob",
        str(glob_pat),
        "--silver-dir",
        str(silver_dir),
        "--config-json",
        str(config_json),
        "--key",
        str(key),
        "--workers",
        str(int(workers)),
        "--jobs",
        str(int(jobs)),
        "--out",
        str(out_path),
    ]
    print("[eval] start:", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def _summarize_eval(path: Path) -> dict:
    df = pd.read_parquet(path)
    inter = (df["silver_kept"] - df["fp_removed"]).astype("int64", copy=False)
    union = (df["silver_kept"] + df["algo_kept"] - inter).astype("int64", copy=False)
    out = {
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
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--glob", default="part-*.jsonl")
    ap.add_argument("--silver-dir", default="Analysis/scoring_data/silver_shardwise_full")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument(
        "--keys",
        default="big_synth_v11_best_contlen550,big_synth_v11_best_contlen550_lsh_exact",
        help="comma-separated config keys to eval vs silver",
    )
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--poll-seconds", type=int, default=60)
    ap.add_argument("--out-dir", default="Analysis/scoring_data/eval_vs_silver_full")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    silver_dir = Path(args.silver_dir)
    config_json = Path(args.config_json)
    out_dir = Path(args.out_dir)

    wait_for_silver(
        data_dir=data_dir,
        glob_pat=str(args.glob),
        silver_dir=silver_dir,
        poll_seconds=int(args.poll_seconds),
    )

    keys = [k.strip() for k in str(args.keys).split(",") if k.strip()]
    if not keys:
        raise ValueError("--keys is empty")

    summaries: list[dict] = []
    for key in keys:
        out_path = out_dir / f"{key}.parquet"
        _eval_one_key(
            data_dir=data_dir,
            glob_pat=str(args.glob),
            silver_dir=silver_dir,
            config_json=config_json,
            key=key,
            workers=int(args.workers),
            jobs=int(args.jobs),
            out_path=out_path,
        )
        summary = _summarize_eval(out_path)
        summary["key"] = key
        summaries.append(summary)
        print("[eval] summary:", json.dumps(summary, ensure_ascii=False), flush=True)

        summary_json = out_dir / "summary.json"
        summary_json.write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[done] written:", out_dir / "summary.json", flush=True)


if __name__ == "__main__":
    main()


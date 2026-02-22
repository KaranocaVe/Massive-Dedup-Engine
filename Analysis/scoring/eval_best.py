from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path

import pandas as pd

from .local_engine import LocalConfig, prepare_df, run_dedup_prepared
from .spec_score import score_output


def _load_cfg(path: Path, key: str) -> LocalConfig:
    raw = json.loads(path.read_text("utf-8"))
    if key not in raw:
        raise KeyError(f"config key not found: {key!r} (available: {sorted(raw.keys())})")
    cfg_raw = dict(raw[key])

    field_names = {f.name for f in dataclasses.fields(LocalConfig)}
    params = {k: v for k, v in cfg_raw.items() if k in field_names}
    return LocalConfig(**params)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-cache", default="Analysis/scoring_data/synth_big.parquet")
    ap.add_argument("--truth-cache", default="Analysis/scoring_data/synth_big_truth.json")
    ap.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap.add_argument(
        "--key",
        default="big_synth_v11_best_contlen550",
        help="config key inside best_configs.json",
    )
    ap.add_argument("--jobs", type=int, default=0, help="parallelism inside a single run (0=all cores)")
    args = ap.parse_args()

    df_in = pd.read_parquet(Path(args.dataset_cache))
    truth = json.loads(Path(args.truth_cache).read_text("utf-8"))
    cfg = _load_cfg(Path(args.config_json), key=args.key)
    cfg = dataclasses.replace(cfg, jobs=int(args.jobs))

    prepared = prepare_df(df_in, cfg=cfg)
    out_df = run_dedup_prepared(prepared, cfg=cfg)
    out_rows = (
        out_df[["doc_id", "content_clean"]]
        .rename(columns={"content_clean": "content"})
        .to_dict("records")
    )
    breakdown = score_output(truth, out_rows)

    print("config:", args.key)
    print("scores:", {"A": breakdown.s_a, "B": breakdown.s_b, "C": breakdown.s_c, "D": breakdown.s_d, "E": breakdown.s_e, "F": breakdown.s_f})
    print("final:", breakdown.final_score)
    print("details:", json.dumps(breakdown.details, ensure_ascii=False))


if __name__ == "__main__":
    main()

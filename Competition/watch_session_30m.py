from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from odps import ODPS


DEFAULT_MC_ENDPOINT = "https://service.cn-chengdu.maxcompute.aliyun.com/api"


@dataclass(frozen=True)
class DagSummary:
    dag_id: str
    status: str
    progress: int | None
    engines: list[str]


def _ensure_mc_endpoint(env: dict[str, str]) -> None:
    endpoint = env.get("MC_ENDPOINT", "").strip()
    if not endpoint.startswith("http://") and not endpoint.startswith("https://"):
        env["MC_ENDPOINT"] = DEFAULT_MC_ENDPOINT


def _make_odps() -> ODPS:
    access_id = os.getenv("MC_ACCESS_ID")
    access_key = os.getenv("MC_ACCESS_KEY")
    project = os.getenv("MC_PROJECT")
    endpoint = os.getenv("MC_ENDPOINT") or DEFAULT_MC_ENDPOINT
    if not access_id or not access_key or not project:
        raise RuntimeError("Missing MC_ACCESS_ID / MC_ACCESS_KEY / MC_PROJECT in environment.")
    return ODPS(access_id, access_key, project=project, endpoint=endpoint)


def _oss_object_count(bucket: str, prefix: str, *, region: str | None = None) -> int | None:
    env = dict(os.environ)
    access_id = (
        env.get("ALIBABA_CLOUD_ACCESS_KEY_ID")
        or env.get("OSS_ACCESS_ID")
        or env.get("MC_ACCESS_ID")
        or ""
    )
    access_key = (
        env.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
        or env.get("OSS_ACCESS_KEY")
        or env.get("MC_ACCESS_KEY")
        or ""
    )
    if access_id and access_key:
        env.setdefault("ALIBABA_CLOUD_ACCESS_KEY_ID", access_id)
        env.setdefault("ALIBABA_CLOUD_ACCESS_KEY_SECRET", access_key)

    try:
        cmd = ["aliyun", "ossutil", "ls", f"oss://{bucket}/{prefix}/", "--limited-num", "1"]
        if region:
            cmd += ["--region", region]
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
    except FileNotFoundError:
        return None
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    m = re.search(r"Object Number is:\s*(\d+)", out)
    if not m:
        return None
    return int(m.group(1))


def _summarize_dags(detail2: dict[str, Any]) -> tuple[list[DagSummary], list[str]]:
    dags = (detail2 or {}).get("dags") or {}
    summaries: list[DagSummary] = []
    failed: list[str] = []
    for dag_id, dag in dags.items():
        status = str(dag.get("status") or "UNKNOWN").upper()
        if status == "FAILED":
            failed.append(dag_id)
        prog_raw = dag.get("progress")
        try:
            progress = int(prog_raw) if prog_raw is not None else None
        except Exception:
            progress = None
        subdags = dag.get("subdags") or []
        engines = sorted({str(sd.get("engine") or "UNKNOWN") for sd in subdags})
        summaries.append(
            DagSummary(
                dag_id=str(dag_id),
                status=status,
                progress=progress,
                engines=engines,
            )
        )
    summaries.sort(key=lambda s: s.dag_id)
    return summaries, failed


def _write_submit_json(path: Path, *, oss_region: str, oss_bucket: str, oss_table_path: str) -> None:
    payload = {
        "oss_region": oss_region,
        "oss_bucket": oss_bucket,
        "oss_table_path": oss_table_path,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check MaxFrame session every 30 minutes until success.")
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--oss-region", required=True)
    parser.add_argument("--oss-bucket", required=True)
    parser.add_argument("--oss-table-path", required=True)
    parser.add_argument("--sleep-seconds", type=int, default=1800)
    parser.add_argument(
        "--log-path",
        type=Path,
        default=Path("Competition/logs/watch_session_30m.log"),
    )
    parser.add_argument(
        "--latest-submit-json",
        type=Path,
        default=Path("Competition/dedup_submit_latest_100g.json"),
    )
    args = parser.parse_args()

    _ensure_mc_endpoint(os.environ)  # type: ignore[arg-type]
    o = _make_odps()
    log_path: Path = args.log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)

    inst_id = args.instance_id

    with log_path.open("a", encoding="utf-8") as f:
        while True:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            inst = o.get_instance(inst_id)
            status = str(inst.status)

            task_statuses = inst.get_task_statuses()
            task_name = next(iter(task_statuses.keys()), None)
            detail2 = inst.get_task_detail2(task_name) if task_name else {}

            dag_summaries, failed_dags = _summarize_dags(detail2)
            f.write(f"[{now}] instance={inst_id} status={status} dags={len(dag_summaries)}\n")
            for ds in dag_summaries:
                f.write(
                    f"  dag={ds.dag_id} status={ds.status} progress={ds.progress} engines={ds.engines}\n"
                )

            if failed_dags:
                f.write(f"  FAILED dags={failed_dags}\n")
                for dag_id in failed_dags[:3]:
                    rs = (
                        (detail2.get("displayResult") or {})
                        .get(dag_id, {})
                        .get("resultStr", "")
                    )
                    rs = (rs or "").strip()
                    if rs:
                        f.write("  --- displayResult ---\n")
                        f.write(rs[:2000] + ("\n...\n" if len(rs) > 2000 else "\n"))
                f.flush()
                try:
                    inst.stop()
                except Exception:
                    pass
                return 2

            if status.endswith("TERMINATED"):
                all_succeeded = all(ds.status == "SUCCEEDED" for ds in dag_summaries) and dag_summaries
                obj_cnt = _oss_object_count(
                    args.oss_bucket, args.oss_table_path, region=args.oss_region
                )
                f.write(f"  oss_objects(sampled)={obj_cnt}\n")
                f.flush()
                if all_succeeded and obj_cnt is not None and obj_cnt > 0:
                    _write_submit_json(
                        args.latest_submit_json,
                        oss_region=args.oss_region,
                        oss_bucket=args.oss_bucket,
                        oss_table_path=args.oss_table_path,
                    )
                    return 0
                return 3

            f.flush()
            try:
                subprocess.run(["sleep", str(args.sleep_seconds)], check=False)
            except FileNotFoundError:
                time.sleep(args.sleep_seconds)


if __name__ == "__main__":
    raise SystemExit(main())

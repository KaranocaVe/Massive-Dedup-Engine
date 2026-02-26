from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from odps import ODPS


DEFAULT_MC_ENDPOINT = "https://service.cn-chengdu.maxcompute.aliyun.com/api"
DEFAULT_INPUT_TABLE = "bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table"
DEFAULT_OSS_REGION = "cn-chengdu"

SESSION_ID_RE = re.compile(r"^session id:\s*([0-9a-zA-Z]+)\s*$")


@dataclass(frozen=True)
class RunConfig:
    run_tag: str
    input_table: str
    instance_num: int
    oss_region: str
    oss_bucket: str
    oss_table_path: str
    external_table_name: str
    submit_json_path: Path
    attempt_log_path: Path
    run_dir: Path


def _now_tag() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _ensure_mc_endpoint(env: dict[str, str]) -> None:
    endpoint = env.get("MC_ENDPOINT", "").strip()
    if not endpoint.startswith("http://") and not endpoint.startswith("https://"):
        env["MC_ENDPOINT"] = DEFAULT_MC_ENDPOINT


def _load_dotenv_if_present() -> None:
    # Convenience: allow running without manually `export`-ing secrets.
    # The notebook reads from environment; this keeps CLI usage consistent.
    candidates = [
        os.path.join(os.getcwd(), ".env"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env")),
    ]
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("export "):
                        line = line[len("export ") :].lstrip()
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip()
                    if not key or key in os.environ:
                        continue
                    if len(value) >= 2 and (
                        (value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")
                    ):
                        value = value[1:-1]
                    os.environ[key] = value
        except OSError:
            pass
        break


def _make_odps() -> ODPS:
    access_id = os.getenv("MC_ACCESS_ID")
    access_key = os.getenv("MC_ACCESS_KEY")
    project = os.getenv("MC_PROJECT")
    endpoint = os.getenv("MC_ENDPOINT") or DEFAULT_MC_ENDPOINT
    if not access_id or not access_key or not project:
        raise RuntimeError("Missing MC_ACCESS_ID / MC_ACCESS_KEY / MC_PROJECT in environment.")
    return ODPS(access_id, access_key, project=project, endpoint=endpoint)


def _upload_py_resource(o: ODPS, *, resource_name: str, file_path: Path) -> None:
    if o.exist_resource(resource_name):
        o.delete_resource(resource_name)
    o.create_resource(resource_name, "py", fileobj=file_path.open("rb"))


def _mk_run_config(
    *,
    attempt: int,
    instance_num: int,
    oss_bucket: str,
    oss_region: str,
    external_table_prefix: str,
    oss_table_prefix: str,
    competition_dir: Path,
) -> RunConfig:
    run_tag = f"{_now_tag()}_a{attempt}"
    oss_table_path = f"{oss_table_prefix}_{run_tag}_100g"
    external_table_name = f"{external_table_prefix}_{run_tag}_100g"
    submit_json_path = competition_dir / f"dedup_submit_{run_tag}_100g.json"
    attempt_log_path = competition_dir / "logs" / f"submit_100g_{run_tag}.log"
    run_dir = competition_dir / "runs" / run_tag
    return RunConfig(
        run_tag=run_tag,
        input_table=os.getenv("MC_INPUT_TABLE", DEFAULT_INPUT_TABLE),
        instance_num=instance_num,
        oss_region=oss_region,
        oss_bucket=oss_bucket,
        oss_table_path=oss_table_path,
        external_table_name=external_table_name,
        submit_json_path=submit_json_path,
        attempt_log_path=attempt_log_path,
        run_dir=run_dir,
    )


def _write_submit_json(cfg: RunConfig) -> None:
    payload = {
        "oss_region": cfg.oss_region,
        "oss_bucket": cfg.oss_bucket,
        "oss_table_path": cfg.oss_table_path,
    }
    cfg.submit_json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _get_session_id_from_log(log_path: Path) -> str | None:
    if not log_path.exists():
        return None
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = SESSION_ID_RE.match(line.strip())
                if m:
                    return m.group(1)
    except OSError:
        return None
    return None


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


def _summarize_task_detail2(detail2: dict[str, Any]) -> dict[str, Any] | None:
    dags = (detail2 or {}).get("dags") or {}
    if not dags:
        return None
    failed_dag_ids = [
        dag_id
        for dag_id, dag in dags.items()
        if str(dag.get("status") or "UNKNOWN").upper() == "FAILED"
    ]
    dag_list = list(dags.values())
    active = [d for d in dag_list if (d.get("status") or "").upper() != "SUCCEEDED"]
    if active:
        dag = max(active, key=lambda d: float(d.get("startTime") or 0))
    else:
        dag = max(dag_list, key=lambda d: float(d.get("endTime") or d.get("startTime") or 0))

    progress_raw = str(dag.get("progress") or "0")
    try:
        progress = int(progress_raw)
    except ValueError:
        progress = 0

    subdags = dag.get("subdags") or []
    sub_counts: dict[str, int] = {}
    failed_subdags = []
    for sd in subdags:
        st = str(sd.get("status") or "UNKNOWN").upper()
        sub_counts[st] = sub_counts.get(st, 0) + 1
        if st == "FAILED":
            failed_subdags.append(sd)

    return {
        "dagId": dag.get("dagId"),
        "status": str(dag.get("status") or "UNKNOWN").upper(),
        "progress": progress,
        "subdag_counts": sub_counts,
        "failed_subdags": failed_subdags[:3],
        "failed_dag_ids": failed_dag_ids,
    }


def _stop_instance_best_effort(o: ODPS, instance_id: str) -> None:
    try:
        o.get_instance(instance_id).stop()
    except Exception:
        return


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=30)
        return
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        return


def _run_attempt(
    *,
    cfg: RunConfig,
    notebook_path: Path,
    competition_dir: Path,
    poll_seconds: int,
    stuck_seconds: int,
    stuck_warmup_seconds: int,
) -> bool:
    cfg.run_dir.mkdir(parents=True, exist_ok=True)
    cfg.attempt_log_path.parent.mkdir(parents=True, exist_ok=True)
    (competition_dir / "runs").mkdir(parents=True, exist_ok=True)

    _write_submit_json(cfg)
    (cfg.run_dir / "submit.json").write_text(cfg.submit_json_path.read_text(encoding="utf-8"))

    env = dict(os.environ)
    _ensure_mc_endpoint(env)
    env["MC_INPUT_TABLE"] = cfg.input_table
    env["MF_INSTANCE_NUM"] = str(cfg.instance_num)
    env["OSS_REGION"] = cfg.oss_region
    env["OSS_BUCKET"] = cfg.oss_bucket
    env["OSS_TABLE_PATH"] = cfg.oss_table_path
    env["OSS_EXTERNAL_TABLE"] = cfg.external_table_name
    env.setdefault("OSS_ACCESS_ID", env.get("MC_ACCESS_ID", ""))
    env.setdefault("OSS_ACCESS_KEY", env.get("MC_ACCESS_KEY", ""))

    print(
        f"[{cfg.run_tag}] submit.json => {cfg.submit_json_path}",
        flush=True,
    )
    print(
        f"[{cfg.run_tag}] OSS => oss://{cfg.oss_bucket}/{cfg.oss_table_path}/",
        flush=True,
    )
    print(f"[{cfg.run_tag}] External table => {cfg.external_table_name}", flush=True)
    print(f"[{cfg.run_tag}] Instance num => {cfg.instance_num}", flush=True)

    # Upload latest UDF helper as MaxCompute PY resource.
    o = _make_odps()
    helper_path = competition_dir / "dedup_engine.py"
    if not helper_path.exists():
        raise FileNotFoundError(helper_path)
    _upload_py_resource(o, resource_name="dedup_engine.py", file_path=helper_path)

    # Execute notebook in a subprocess (blocking until job finishes / fails).
    runner_path = competition_dir / "run_ipynb.py"
    with cfg.attempt_log_path.open("a", encoding="utf-8") as log_f:
        log_f.write(f"\n===== RUN {cfg.run_tag} START {datetime.now().isoformat()} =====\n")
        log_f.flush()
        proc = subprocess.Popen(
            [sys.executable, str(runner_path), str(notebook_path)],
            cwd=str(competition_dir.parent),
            env=env,
            stdout=log_f,
            stderr=log_f,
            text=True,
        )

    start_ts = time.time()
    session_id: str | None = None
    last_progress = -1
    last_dag_id: str | None = None
    last_progress_ts = start_ts

    while True:
        rc = proc.poll()
        if session_id is None:
            session_id = _get_session_id_from_log(cfg.attempt_log_path)
            if session_id:
                (cfg.run_dir / "session_id.txt").write_text(session_id + "\n", encoding="utf-8")
                print(f"[{cfg.run_tag}] session_id={session_id}", flush=True)

        if session_id:
            try:
                inst = o.get_instance(session_id)
                status = inst.status
            except Exception as e:
                print(f"[{cfg.run_tag}] WARN: cannot fetch instance ({type(e).__name__}): {e}", flush=True)
                status = None

            if status is not None:
                if str(status).endswith("RUNNING"):
                    try:
                        task_statuses = inst.get_task_statuses()
                        task_name = next(iter(task_statuses.keys()), None)
                        detail2 = inst.get_task_detail2(task_name) if task_name else {}
                        summ = _summarize_task_detail2(detail2)
                    except Exception as e:
                        summ = None
                        print(
                            f"[{cfg.run_tag}] WARN: cannot fetch detail2 ({type(e).__name__}): {e}",
                            flush=True,
                        )

                    if summ:
                        dag_id = str(summ.get("dagId") or "")
                        if dag_id and dag_id != last_dag_id:
                            last_dag_id = dag_id
                            last_progress = -1
                            last_progress_ts = time.time()
                        progress = summ["progress"]
                        print(
                            f"[{cfg.run_tag}] DAG {summ['status']} dagId={dag_id} "
                            f"progress={progress} subdags={summ['subdag_counts']}",
                            flush=True,
                        )
                        if summ.get("failed_dag_ids"):
                            print(
                                f"[{cfg.run_tag}] FAILED dag detected {summ['failed_dag_ids']}; stopping instance.",
                                flush=True,
                            )
                            _stop_instance_best_effort(o, session_id)
                            _terminate_process_tree(proc)
                            return False
                        if summ["failed_subdags"]:
                            print(f"[{cfg.run_tag}] FAILED subdag detected; stopping instance.", flush=True)
                            _stop_instance_best_effort(o, session_id)
                            _terminate_process_tree(proc)
                            return False
                        if progress > last_progress:
                            last_progress = progress
                            last_progress_ts = time.time()
                        else:
                            now = time.time()
                            if now - start_ts > stuck_warmup_seconds and now - last_progress_ts > stuck_seconds:
                                print(
                                    f"[{cfg.run_tag}] STUCK (no progress for {int(now-last_progress_ts)}s); stopping instance.",
                                    flush=True,
                                )
                                _stop_instance_best_effort(o, session_id)
                                _terminate_process_tree(proc)
                                return False
                else:
                    # TERMINATED / FAILED etc.
                    # Instance-level success can be misleading for MaxFrame; verify DAGs and OSS output.
                    try:
                        task_statuses = inst.get_task_statuses()
                        task_name = next(iter(task_statuses.keys()), None)
                        detail2 = inst.get_task_detail2(task_name) if task_name else {}
                        summ = _summarize_task_detail2(detail2) or {}
                        failed_dags = summ.get("failed_dag_ids") or []
                    except Exception:
                        failed_dags = ["UNKNOWN"]

                    ok = not failed_dags
                    print(f"[{cfg.run_tag}] instance status={status} dag_ok={ok}", flush=True)
                    if not ok:
                        print(f"[{cfg.run_tag}] failed dags: {failed_dags}", flush=True)
                        return False

                    obj_cnt = _oss_object_count(
                        cfg.oss_bucket, cfg.oss_table_path, region=cfg.oss_region
                    )
                    print(f"[{cfg.run_tag}] OSS object count (sampled) = {obj_cnt}", flush=True)
                    if obj_cnt is None or obj_cnt <= 0:
                        print(f"[{cfg.run_tag}] OSS path empty or unreadable; treat as failure.", flush=True)
                        return False

                    # Promote submit json for convenience.
                    latest = competition_dir / "dedup_submit_latest_100g.json"
                    shutil.copyfile(cfg.submit_json_path, latest)
                    print(f"[{cfg.run_tag}] DONE: {latest}", flush=True)
                    return True

        if rc is not None:
            print(f"[{cfg.run_tag}] local notebook runner exited rc={rc}", flush=True)
            if session_id:
                _stop_instance_best_effort(o, session_id)
            return False

        time.sleep(poll_seconds)


def main() -> int:
    _load_dotenv_if_present()

    parser = argparse.ArgumentParser(description="Submit 100g MaxFrame job and monitor overnight.")
    parser.add_argument(
        "--notebook",
        type=Path,
        default=Path("Competition/dedup_starter.ipynb"),
        help="Notebook path (default: Competition/dedup_starter.ipynb).",
    )
    parser.add_argument("--max-attempts", type=int, default=int(os.getenv("MAX_ATTEMPTS", "5")))
    parser.add_argument("--instance-num", type=int, default=int(os.getenv("MF_INSTANCE_NUM", "1000")))
    parser.add_argument("--poll-seconds", type=int, default=int(os.getenv("POLL_SECONDS", "60")))
    parser.add_argument("--stuck-seconds", type=int, default=int(os.getenv("STUCK_SECONDS", "3600")))
    parser.add_argument(
        "--stuck-warmup-seconds",
        type=int,
        default=int(os.getenv("STUCK_WARMUP_SECONDS", "1800")),
    )
    parser.add_argument(
        "--oss-region",
        type=str,
        default=os.getenv("OSS_REGION", DEFAULT_OSS_REGION) or DEFAULT_OSS_REGION,
    )
    parser.add_argument("--oss-bucket", type=str, default=os.getenv("OSS_BUCKET", "").strip())
    parser.add_argument(
        "--external-table-prefix",
        type=str,
        default=os.getenv("OSS_EXTERNAL_TABLE_PREFIX", "tianchi_dedup_ext_submit"),
    )
    parser.add_argument(
        "--oss-table-prefix",
        type=str,
        default=os.getenv("OSS_TABLE_PREFIX", "dedup_result/submit_run"),
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    competition_dir = repo_root / "Competition"
    notebook_path = (repo_root / args.notebook).resolve()
    if not notebook_path.exists():
        raise FileNotFoundError(notebook_path)

    if not args.oss_bucket:
        raise RuntimeError("Missing OSS_BUCKET in env or --oss-bucket.")

    # Ensure endpoint looks like a URL for both MaxFrame and ODPS.
    _ensure_mc_endpoint(os.environ)  # type: ignore[arg-type]

    print(f"repo_root={repo_root}", flush=True)
    print(f"notebook={notebook_path}", flush=True)
    print(f"max_attempts={args.max_attempts}", flush=True)

    for attempt in range(1, args.max_attempts + 1):
        cfg = _mk_run_config(
            attempt=attempt,
            instance_num=args.instance_num,
            oss_bucket=args.oss_bucket,
            oss_region=args.oss_region,
            external_table_prefix=args.external_table_prefix,
            oss_table_prefix=args.oss_table_prefix,
            competition_dir=competition_dir,
        )
        ok = _run_attempt(
            cfg=cfg,
            notebook_path=notebook_path,
            competition_dir=competition_dir,
            poll_seconds=args.poll_seconds,
            stuck_seconds=args.stuck_seconds,
            stuck_warmup_seconds=args.stuck_warmup_seconds,
        )
        if ok:
            return 0
        print(f"[{cfg.run_tag}] attempt failed; retrying...", flush=True)
        time.sleep(30)

    print("All attempts failed.", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

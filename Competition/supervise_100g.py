from __future__ import annotations

import argparse
import json
import os
import re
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

RUN_TAG_RE = re.compile(r"^\[([0-9]{8}_[0-9]{6}_a[0-9]+)\]")
SESSION_ID_RE = re.compile(r"^\[[^\]]+\]\s*session_id=([0-9a-zA-Z]+)\s*$")
OSS_PATH_RE = re.compile(r"^\[[^\]]+\]\s*OSS => oss://([^/]+)/([^\\s]+)/\s*$")

_STOP = False


def _handle_stop(_signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True


@dataclass(frozen=True)
class StatusSnapshot:
    now: str
    daemon_pid: int | None
    daemon_running: bool
    run_tag: str | None
    session_id: str | None
    oss_bucket: str | None
    oss_prefix: str | None
    oss_object_count: int | None
    odps_status: str | None
    dag_status: str | None
    dag_progress: int | None
    subdag_counts: dict[str, int] | None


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


def _read_pid(pid_path: Path) -> int | None:
    try:
        s = pid_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _tail_lines(path: Path, *, n: int = 300) -> list[str]:
    try:
        proc = subprocess.run(
            ["tail", "-n", str(n), str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return []
    return (proc.stdout or "").splitlines()


def _parse_daemon_log(log_path: Path) -> tuple[str | None, str | None, str | None, str | None]:
    run_tag = None
    session_id = None
    oss_bucket = None
    oss_prefix = None
    for line in reversed(_tail_lines(log_path, n=800)):
        if run_tag is None:
            m = RUN_TAG_RE.match(line.strip())
            if m:
                run_tag = m.group(1)
        if session_id is None:
            m = SESSION_ID_RE.match(line.strip())
            if m:
                session_id = m.group(1)
        if oss_bucket is None or oss_prefix is None:
            m = OSS_PATH_RE.match(line.strip())
            if m:
                oss_bucket = m.group(1)
                oss_prefix = m.group(2)
        if run_tag and session_id and oss_bucket and oss_prefix:
            break
    return run_tag, session_id, oss_bucket, oss_prefix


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


def _summarize_task_detail2(detail2: dict[str, Any]) -> tuple[str | None, int | None, dict[str, int] | None]:
    dags = (detail2 or {}).get("dags") or {}
    if not dags:
        return None, None, None
    dag_list = list(dags.values())
    active = [d for d in dag_list if (d.get("status") or "").upper() != "SUCCEEDED"]
    if active:
        dag = max(active, key=lambda d: float(d.get("startTime") or 0))
    else:
        dag = max(dag_list, key=lambda d: float(d.get("endTime") or d.get("startTime") or 0))

    dag_status = str(dag.get("status") or "UNKNOWN").upper()
    progress_raw = str(dag.get("progress") or "0")
    try:
        progress = int(progress_raw)
    except ValueError:
        progress = None

    subdags = dag.get("subdags") or []
    sub_counts: dict[str, int] = {}
    for sd in subdags:
        st = str(sd.get("status") or "UNKNOWN").upper()
        sub_counts[st] = sub_counts.get(st, 0) + 1

    return dag_status, progress, sub_counts


def _start_daemon(repo_root: Path, *, daemon_log: Path, daemon_pid_path: Path) -> int:
    env = dict(os.environ)
    _ensure_mc_endpoint(env)
    env.setdefault("MC_INPUT_TABLE", DEFAULT_INPUT_TABLE)
    env.setdefault("MF_INSTANCE_NUM", "1000")
    env.setdefault("OSS_REGION", DEFAULT_OSS_REGION)
    env.setdefault("OSS_ACCESS_ID", env.get("MC_ACCESS_ID", ""))
    env.setdefault("OSS_ACCESS_KEY", env.get("MC_ACCESS_KEY", ""))
    # Keep trying; supervisor will still enforce 30m checks.
    env.setdefault("MAX_ATTEMPTS", "999")
    env.setdefault("POLL_SECONDS", "120")
    env.setdefault("STUCK_WARMUP_SECONDS", "1800")
    env.setdefault("STUCK_SECONDS", "5400")

    daemon_log.parent.mkdir(parents=True, exist_ok=True)
    # Append to avoid truncating useful context.
    f = daemon_log.open("a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(repo_root / "Competition" / "submit_100g_daemon.py")],
        cwd=str(repo_root),
        env=env,
        stdout=f,
        stderr=f,
        text=True,
        start_new_session=True,
    )
    daemon_pid_path.write_text(str(proc.pid) + "\n", encoding="utf-8")
    return proc.pid


def _check_success(repo_root: Path) -> tuple[bool, dict[str, Any] | None]:
    latest = repo_root / "Competition" / "dedup_submit_latest_100g.json"
    if not latest.exists():
        return False, None
    try:
        payload = json.loads(latest.read_text(encoding="utf-8"))
    except Exception:
        return False, None
    bucket = payload.get("oss_bucket")
    prefix = payload.get("oss_table_path")
    region = payload.get("oss_region")
    if not bucket or not prefix or not region:
        return False, payload
    cnt = _oss_object_count(str(bucket), str(prefix), region=str(region))
    return bool(cnt and cnt > 0), payload


def _snapshot(repo_root: Path) -> StatusSnapshot:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_dir = repo_root / "Competition" / "logs"
    daemon_log = log_dir / "submit_100g_daemon.log"
    daemon_pid_path = log_dir / "submit_100g_daemon.pid"

    daemon_pid = _read_pid(daemon_pid_path)
    daemon_running = bool(daemon_pid is not None and _pid_running(daemon_pid))

    run_tag, session_id, oss_bucket, oss_prefix = _parse_daemon_log(daemon_log)
    oss_object_count = None
    if oss_bucket and oss_prefix:
        oss_object_count = _oss_object_count(oss_bucket, oss_prefix)

    odps_status = None
    dag_status = None
    dag_progress = None
    subdag_counts = None
    if session_id:
        try:
            o = _make_odps()
            inst = o.get_instance(session_id)
            odps_status = str(inst.status)
            try:
                task_statuses = inst.get_task_statuses()
                task_name = next(iter(task_statuses.keys()), None)
                if task_name:
                    detail2 = inst.get_task_detail2(task_name)
                    dag_status, dag_progress, subdag_counts = _summarize_task_detail2(detail2)
            except Exception:
                pass
        except Exception:
            pass

    return StatusSnapshot(
        now=now,
        daemon_pid=daemon_pid,
        daemon_running=daemon_running,
        run_tag=run_tag,
        session_id=session_id,
        oss_bucket=oss_bucket,
        oss_prefix=oss_prefix,
        oss_object_count=oss_object_count,
        odps_status=odps_status,
        dag_status=dag_status,
        dag_progress=dag_progress,
        subdag_counts=subdag_counts,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Supervisor: check status every 30 min until success.")
    parser.add_argument("--sleep-seconds", type=int, default=1800)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    log_dir = repo_root / "Competition" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    supervise_log = log_dir / "supervise_100g.log"
    supervise_pid = log_dir / "supervise_100g.pid"

    supervise_pid.write_text(str(os.getpid()) + "\n", encoding="utf-8")

    # Ensure endpoint looks like a URL for both MaxFrame and ODPS.
    _ensure_mc_endpoint(os.environ)  # type: ignore[arg-type]

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    with supervise_log.open("a", encoding="utf-8") as f:
        while not _STOP:
            ok, payload = _check_success(repo_root)
            if ok:
                f.write(f"[{datetime.now().isoformat()}] SUCCESS: dedup_submit_latest_100g.json ready\n")
                f.flush()
                return 0

            snap = _snapshot(repo_root)
            f.write(
                f"[{snap.now}] daemon_pid={snap.daemon_pid} running={snap.daemon_running} "
                f"run_tag={snap.run_tag} session_id={snap.session_id} "
                f"odps_status={snap.odps_status} dag={snap.dag_status} progress={snap.dag_progress} "
                f"oss_objects={snap.oss_object_count}\n"
            )
            if snap.subdag_counts:
                f.write(f"  subdags={snap.subdag_counts}\n")
            if payload:
                f.write(f"  latest_json_present_but_empty_or_unreadable: {payload}\n")
            f.flush()

            # Ensure daemon is running; restart if needed.
            daemon_pid_path = log_dir / "submit_100g_daemon.pid"
            daemon_log = log_dir / "submit_100g_daemon.log"
            daemon_pid = _read_pid(daemon_pid_path)
            if daemon_pid is None or not _pid_running(daemon_pid):
                try:
                    new_pid = _start_daemon(repo_root, daemon_log=daemon_log, daemon_pid_path=daemon_pid_path)
                    f.write(f"[{datetime.now().isoformat()}] restarted submit_100g_daemon pid={new_pid}\n")
                    f.flush()
                except Exception as e:
                    f.write(f"[{datetime.now().isoformat()}] ERROR: cannot restart daemon: {type(e).__name__}: {e}\n")
                    f.flush()

            for _ in range(args.sleep_seconds):
                if _STOP:
                    break
                time.sleep(1)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

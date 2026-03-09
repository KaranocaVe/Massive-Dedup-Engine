#!/usr/bin/env python3
"""
MaxCompute CU usage report (last N days, daily + total).

This script queries MaxCompute job observation data via `aliyun maxcompute ListJobInfos`
and aggregates the returned `cuUsage` field.

Examples:
  python3 Analysis/mc_cu_usage_report.py --project dedupenginemassive
  python3 Analysis/mc_cu_usage_report.py --project dedupenginemassive --days 7 --tz Asia/Shanghai
  python3 Analysis/mc_cu_usage_report.py --project dedupenginemassive --bucket submitted
  python3 Analysis/mc_cu_usage_report.py --project dedupenginemassive --json

Notes:
  - `cuUsage` is returned as an integer by the MaxCompute API. This script reports:
      * `cu_usage_raw`: sum of raw `cuUsage` (ignoring <= 0)
      * `cu`: `cu_usage_raw / scale` (default scale=1_000_000)
  - By default, daily buckets are based on `endAtTime` (job end time). Use `--bucket submitted`
    to bucket by `submittedAtTime` instead.
  - The `ListJobInfos` API only allows querying a time span < 7 days; this script auto-splits
    the query into smaller chunks and merges results.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class JobAgg:
    jobs_total: int = 0
    jobs_with_cu: int = 0
    cu_usage_raw: int = 0

    def add_job(self, cu_usage: int | float | None) -> "JobAgg":
        jobs_total = self.jobs_total + 1
        if isinstance(cu_usage, (int, float)) and cu_usage > 0:
            return JobAgg(
                jobs_total=jobs_total,
                jobs_with_cu=self.jobs_with_cu + 1,
                cu_usage_raw=self.cu_usage_raw + int(cu_usage),
            )
        return JobAgg(jobs_total=jobs_total, jobs_with_cu=self.jobs_with_cu, cu_usage_raw=self.cu_usage_raw)


def _load_dotenv_if_present() -> None:
    # Optional convenience: load `.env` to pick up project / credential variables without requiring `source .env`.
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
                    if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
                        value = value[1:-1]
                    os.environ[key] = value
        except OSError:
            pass
        break


def _run_aliyun_json(argv: list[str], *, retries: int = 3, retry_backoff_s: float = 0.6) -> dict:
    def _redact_argv(parts: list[str]) -> str:
        sensitive_flags = {"--access-key-id", "--access-key-secret", "--sts-token", "--private-key"}
        redacted: list[str] = []
        i = 0
        while i < len(parts):
            item = parts[i]
            if item in sensitive_flags and i + 1 < len(parts):
                redacted.extend([item, "***REDACTED***"])
                i += 2
                continue
            redacted.append(item)
            i += 1
        return " ".join(redacted)

    last_err: str | None = None
    for attempt in range(retries):
        proc = subprocess.run(argv, capture_output=True, text=True)
        if proc.returncode == 0:
            try:
                return json.loads(proc.stdout)
            except json.JSONDecodeError as e:
                raise RuntimeError(f"aliyun returned non-JSON output: {e}\nstdout:\n{proc.stdout[:2000]}") from e
        last_err = (proc.stderr or proc.stdout or "").strip()
        if attempt + 1 < retries:
            time.sleep(retry_backoff_s * (2**attempt))
    raise RuntimeError(f"aliyun failed: {_redact_argv(argv)}\n{last_err}")


def _aliyun_base_args() -> list[str]:
    env = os.environ
    access_id = (
        env.get("ALIYUN_ACCESS_KEY_ID")
        or env.get("ALIBABA_CLOUD_ACCESS_KEY_ID")
        or env.get("MC_ACCESS_ID")
        or ""
    )
    access_key = (
        env.get("ALIYUN_ACCESS_KEY_SECRET")
        or env.get("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
        or env.get("MC_ACCESS_KEY")
        or ""
    )
    sts_token = (
        env.get("ALIYUN_STS_TOKEN")
        or env.get("ALIBABA_CLOUD_STS_TOKEN")
        or env.get("ALIBABA_CLOUD_SECURITY_TOKEN")
        or env.get("MC_STS_TOKEN")
        or ""
    )
    profile = env.get("ALIYUN_PROFILE") or ""

    argv = ["aliyun"]
    if access_id and access_key:
        argv += ["--access-key-id", access_id, "--access-key-secret", access_key]
        if sts_token:
            argv += ["--sts-token", sts_token]
    elif profile:
        argv += ["--profile", profile]
    return argv


def _get_project_region(project_name: str) -> str | None:
    try:
        resp = _run_aliyun_json(_aliyun_base_args() + ["maxcompute", "GetProject", "--projectName", project_name], retries=1)
    except Exception:
        return None
    region = (resp.get("data") or {}).get("regionId")
    return region if isinstance(region, str) and region else None


def _iter_job_infos_range(
    *,
    project: str,
    from_ts: int,
    to_ts: int,
    page_size: int,
    region: str | None,
    quota_nickname: str | None,
    job_owner: str | None,
    verbose: bool,
    label: str,
) -> tuple[int, "callable[[], 'iter[dict]']"]:
    base_body: dict = {"projectName": project, "from": int(from_ts), "to": int(to_ts)}
    if quota_nickname:
        base_body["quotaNickname"] = quota_nickname
    if job_owner:
        base_body["jobOwnerList"] = [job_owner]

    common_args = _aliyun_base_args() + ["maxcompute", "ListJobInfos", "--pageSize", str(page_size)]
    if region:
        common_args += ["--region", region]

    def fetch_page(page_number: int) -> dict:
        args = common_args + ["--pageNumber", str(page_number), "--body", json.dumps(base_body, ensure_ascii=False)]
        return _run_aliyun_json(args)

    first = fetch_page(1)
    data = first.get("data") or {}
    total_count = int(data.get("totalCount") or 0)

    def job_iter():
        if total_count <= 0:
            return
        pages = int(math.ceil(total_count / page_size))
        for p in range(1, pages + 1):
            resp = first if p == 1 else fetch_page(p)
            jobs = (resp.get("data") or {}).get("jobInfoList") or []
            if not isinstance(jobs, list):
                jobs = []
            for j in jobs:
                yield j
            if verbose and (p == 1 or p == pages or p % 10 == 0):
                done = min(p * page_size, total_count)
                print(f"[ListJobInfos:{label}] page {p}/{pages} ({done}/{total_count} jobs)", file=sys.stderr)

    return total_count, job_iter


def _bucket_date(ts: int, tz: ZoneInfo) -> date:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tz).date()


def main() -> int:
    _load_dotenv_if_present()

    parser = argparse.ArgumentParser(description="MaxCompute CU usage report (daily + total) via aliyun CLI.")
    parser.add_argument("--project", default=None, help="MaxCompute project name (default: $MC_PROJECT or .env).")
    parser.add_argument("--days", type=int, default=7, help="How many days to report (default: 7).")
    parser.add_argument("--tz", default="Asia/Shanghai", help='Timezone for daily buckets (default: "Asia/Shanghai").')
    parser.add_argument(
        "--bucket",
        choices=["end", "submitted"],
        default="end",
        help='Bucket by "end" (endAtTime) or "submitted" (submittedAtTime). Default: end.',
    )
    parser.add_argument(
        "--pad-days",
        type=int,
        default=2,
        help="(Only for --bucket end) Extend per-day query by +/- pad_days to include long-running jobs. Max: 2. Default: 2.",
    )
    parser.add_argument(
        "--scale",
        type=int,
        default=1_000_000,
        help="Convert CU as cuUsage_raw / scale (default: 1_000_000). Use 1 to disable conversion.",
    )
    parser.add_argument("--page-size", type=int, default=100, help="ListJobInfos page size (default: 100).")
    parser.add_argument("--quota-nickname", default=None, help="Optional quota nickname filter.")
    parser.add_argument("--job-owner", default=None, help="Optional job owner filter (e.g. ALIYUN$xxx@aliyun.com).")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of a table.")
    parser.add_argument("--verbose", action="store_true", help="Print progress to stderr.")
    args = parser.parse_args()

    if not args.project:
        args.project = os.getenv("MC_PROJECT")
    if not args.project:
        print("ERROR: --project is required (or set $MC_PROJECT).", file=sys.stderr)
        return 2
    if args.days <= 0:
        print("ERROR: --days must be > 0.", file=sys.stderr)
        return 2
    if args.page_size <= 0:
        print("ERROR: --page-size must be > 0.", file=sys.stderr)
        return 2
    if args.scale <= 0:
        print("ERROR: --scale must be > 0.", file=sys.stderr)
        return 2
    if args.pad_days < 0 or args.pad_days > 2:
        print("ERROR: --pad-days must be in [0, 2] (ListJobInfos time span limit is < 7 days).", file=sys.stderr)
        return 2

    tz = ZoneInfo(args.tz)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(tz)
    end_ts = int(now_utc.timestamp())
    start_local = datetime.combine(now_local.date() - timedelta(days=args.days - 1), datetime.min.time(), tzinfo=tz)
    start_ts = int(start_local.astimezone(timezone.utc).timestamp())

    region = _get_project_region(args.project)

    # Prepare buckets for the requested date range (inclusive).
    days: list[date] = []
    d = start_local.date()
    while d <= now_local.date():
        days.append(d)
        d += timedelta(days=1)

    by_day: dict[date, JobAgg] = {day: JobAgg() for day in days}
    overall = JobAgg()

    time_field = "submittedAtTime" if args.bucket == "submitted" else "endAtTime"
    skipped_missing_time = 0
    skipped_out_of_range = 0

    day_set = set(days)

    pad_s = int(args.pad_days) * 86400
    query_start_ts = start_ts if args.bucket == "submitted" else max(0, start_ts - pad_s)
    query_end_ts = end_ts
    if query_end_ts < query_start_ts:
        print("ERROR: invalid query time range computed.", file=sys.stderr)
        return 2

    # ListJobInfos requires time span < 7 days. Use a conservative 6-day chunk size.
    chunk_span_s = 6 * 86400
    query_summaries: list[dict] = []

    chunk_start = query_start_ts
    chunk_idx = 0
    while chunk_start <= query_end_ts:
        chunk_idx += 1
        chunk_end = min(chunk_start + chunk_span_s - 1, query_end_ts)
        total_count, job_iter = _iter_job_infos_range(
            project=args.project,
            from_ts=chunk_start,
            to_ts=chunk_end,
            page_size=args.page_size,
            region=region,
            quota_nickname=args.quota_nickname,
            job_owner=args.job_owner,
            verbose=args.verbose,
            label=f"chunk{chunk_idx}",
        )
        query_summaries.append(
            {
                "chunk": chunk_idx,
                "from_ts": chunk_start,
                "to_ts": chunk_end,
                "total_jobs_in_query": total_count,
            }
        )

        for job in job_iter():
            if not isinstance(job, dict):
                continue
            ts = job.get(time_field)
            if not isinstance(ts, int) or ts <= 0:
                skipped_missing_time += 1
                continue
            if ts < start_ts or ts > end_ts:
                skipped_out_of_range += 1
                continue
            day = _bucket_date(ts, tz)
            if day not in day_set:
                skipped_out_of_range += 1
                continue
            cu_usage = job.get("cuUsage")
            by_day[day] = by_day[day].add_job(cu_usage)
            overall = overall.add_job(cu_usage)

        chunk_start = chunk_end + 1

    def to_cu(raw: int) -> float:
        return raw / float(args.scale)

    if args.json:
        payload = {
            "project": args.project,
            "region": region,
            "timezone": args.tz,
            "bucket": args.bucket,
            "pad_days": args.pad_days,
            "scale": args.scale,
            "range": {
                "start_local": start_local.isoformat(),
                "end_local": now_local.isoformat(),
                "start_ts": start_ts,
                "end_ts": end_ts,
            },
            "source": {"queries": query_summaries},
            "skipped": {"missing_time": skipped_missing_time, "out_of_range": skipped_out_of_range},
            "daily": [
                {
                    "date": str(d),
                    "jobs_total": by_day[d].jobs_total,
                    "jobs_with_cu": by_day[d].jobs_with_cu,
                    "cu_usage_raw": by_day[d].cu_usage_raw,
                    "cu": to_cu(by_day[d].cu_usage_raw),
                }
                for d in days
            ],
            "total": {
                "jobs_total": overall.jobs_total,
                "jobs_with_cu": overall.jobs_with_cu,
                "cu_usage_raw": overall.cu_usage_raw,
                "cu": to_cu(overall.cu_usage_raw),
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    # Table output
    header = (
        f"Project: {args.project}"
        + (f" (region={region})" if region else "")
        + f"\nTZ: {args.tz} | Bucket: {time_field} | Scale: cu = cuUsage_raw/{args.scale}"
        + f"\nRange: {start_local.isoformat()}  ->  {now_local.isoformat()}"
    )
    print(header)
    print()

    rows = []
    for d in days:
        agg = by_day[d]
        rows.append(
            (
                str(d),
                agg.jobs_total,
                agg.jobs_with_cu,
                agg.cu_usage_raw,
                f"{to_cu(agg.cu_usage_raw):.6f}",
            )
        )

    total_row = ("TOTAL", overall.jobs_total, overall.jobs_with_cu, overall.cu_usage_raw, f"{to_cu(overall.cu_usage_raw):.6f}")

    # Print with simple fixed columns (no external deps).
    cols = ["date", "jobs", "jobs_with_cu", "cuUsage_raw", "cu"]
    widths = [len(c) for c in cols]
    for r in rows + [total_row]:
        for i, v in enumerate(r):
            widths[i] = max(widths[i], len(str(v)))

    def fmt_row(r: tuple) -> str:
        return "  ".join(str(v).rjust(widths[i]) for i, v in enumerate(r))

    print(fmt_row(tuple(cols)))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print(fmt_row(r))
    print("  ".join("=" * w for w in widths))
    print(fmt_row(total_row))

    if args.verbose:
        print(
            f"\n[debug] chunks={len(query_summaries)} skipped_missing_{time_field}={skipped_missing_time} skipped_out_of_range={skipped_out_of_range}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

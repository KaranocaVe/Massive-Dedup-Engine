from __future__ import annotations

import os
from pathlib import Path


DEFAULT_MC_ENDPOINT = "https://service.cn-<region>.maxcompute.aliyun.com/api"


def load_env_file(path: str | Path = ".env") -> dict[str, str]:
    env: dict[str, str] = {}
    env_path = Path(path)
    if not env_path.is_file():
        return env
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        if key:
            env[key] = value
    return env


def merged_env(path: str | Path = ".env") -> dict[str, str]:
    merged = load_env_file(path)
    for key, value in os.environ.items():
        if value:
            merged[key] = value
    return merged


def require_value(name: str, value: str | None) -> str:
    if value and value.strip():
        return value.strip()
    raise SystemExit(f"Missing {name}. Export it or add it to .env.")


def make_odps(env: dict[str, str] | None = None, *, default_endpoint: str = DEFAULT_MC_ENDPOINT):
    from odps import ODPS

    env = env or merged_env()
    access_id = require_value("MC_ACCESS_ID", env.get("MC_ACCESS_ID"))
    access_key = require_value("MC_ACCESS_KEY", env.get("MC_ACCESS_KEY"))
    project = require_value("MC_PROJECT", env.get("MC_PROJECT"))
    endpoint = (env.get("MC_ENDPOINT") or default_endpoint).strip()
    return ODPS(access_id, access_key, project=project, endpoint=endpoint)


def resolve_session_id(env: dict[str, str] | None = None) -> str:
    env = env or merged_env()
    return require_value("SESSION_ID", env.get("SESSION_ID"))


def resolve_external_table_name(env: dict[str, str] | None = None) -> str:
    env = env or merged_env()
    table_name = (env.get("ODPS_TABLE_NAME") or "").strip()
    if table_name:
        return table_name
    run_tag = (env.get("RUN_TAG") or "").strip()
    prefix = (env.get("OSS_EXTERNAL_TABLE_PREFIX") or "tianchi_dedup_ext_submit").strip()
    if run_tag:
        return f"{prefix}_{run_tag}_100g"
    raise SystemExit("Missing ODPS_TABLE_NAME or RUN_TAG. Export one or add it to .env.")


def resolve_oss_prefix(env: dict[str, str] | None = None) -> str:
    env = env or merged_env()
    prefix = (env.get("OSS_OBJECT_PREFIX") or "").strip()
    if prefix:
        return prefix if prefix.endswith("/") else f"{prefix}/"
    run_tag = (env.get("RUN_TAG") or "").strip()
    base_prefix = (env.get("OSS_TABLE_PREFIX") or "dedup_result/submit_run").strip()
    if run_tag:
        return f"{base_prefix}_{run_tag}_100g/"
    raise SystemExit("Missing OSS_OBJECT_PREFIX or RUN_TAG. Export one or add it to .env.")

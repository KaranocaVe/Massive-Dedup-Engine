#!/usr/bin/env python3
"""Download the 1G table from MaxCompute to local files via Tunnel.

Fill in credentials via env vars or edit defaults below.
"""

import os
import sys
from odps import ODPS
from odps.tunnel import TableTunnel

PROJECT = os.getenv("MC_PROJECT", "")
ACCESS_ID = os.getenv("MC_ACCESS_ID", "")
ACCESS_KEY = os.getenv("MC_ACCESS_KEY", "")
ENDPOINT = os.getenv("MC_ENDPOINT", "")

TABLE = os.getenv(
    "MC_TABLE",
    "bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table_1g",
)
OUTPUT_DIR = os.getenv("OUTPUT_DIR", "./data_1g")
SHARD_ROWS = int(os.getenv("SHARD_ROWS", "200000"))  # rows per local file


def require(val: str, name: str) -> str:
    if not val:
        print(f"Missing {name}. Set env var {name}.", file=sys.stderr)
        sys.exit(2)
    return val


def load_dotenv(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"").strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def normalize_endpoint(endpoint: str) -> str:
    if endpoint.startswith("http://") or endpoint.startswith("https://"):
        return endpoint
    # Treat bare region like "cn-chengdu" as MaxCompute endpoint
    return f"https://service.{endpoint}.maxcompute.aliyun.com/api"


def main() -> None:
    load_dotenv(".env")
    access_id = require(os.getenv("MC_ACCESS_ID", ACCESS_ID), "MC_ACCESS_ID")
    access_key = require(os.getenv("MC_ACCESS_KEY", ACCESS_KEY), "MC_ACCESS_KEY")
    project = require(os.getenv("MC_PROJECT", PROJECT), "MC_PROJECT")
    endpoint = require(os.getenv("MC_ENDPOINT", ENDPOINT), "MC_ENDPOINT")
    endpoint = normalize_endpoint(endpoint)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    o = ODPS(access_id, access_key, project, endpoint=endpoint)
    t = o.get_table(TABLE)

    tunnel = TableTunnel(o)
    download_session = tunnel.create_download_session(t)
    total = download_session.count

    print(f"table: {TABLE}")
    print(f"endpoint: {endpoint}")
    print(f"rows: {total}")

    column_names = [c.name for c in t.schema.columns]
    doc_id_idx = column_names.index("doc_id")
    content_idx = column_names.index("content")

    with download_session.open_record_reader(0, total) as reader:
        file_idx = 0
        row_idx = 0
        out = None
        out_path = None
        try:
            for record in reader:
                if row_idx % SHARD_ROWS == 0:
                    if out:
                        out.close()
                    out_path = os.path.join(OUTPUT_DIR, f"part-{file_idx:04d}.jsonl")
                    out = open(out_path, "w", encoding="utf-8")
                    file_idx += 1

                doc_id = record[doc_id_idx]
                content = record[content_idx]
                # Minimal JSONL (no external deps)
                line = (
                    "{"
                    + f"\"doc_id\":{json_escape(doc_id)},"
                    + f"\"content\":{json_escape(content)}"
                    + "}\n"
                )
                out.write(line)
                row_idx += 1

                if row_idx % 100000 == 0:
                    print(f"written {row_idx} rows -> {out_path}")
        finally:
            if out:
                out.close()

    print("done")


def json_escape(val) -> str:
    if val is None:
        return "null"
    # simple, sufficient for strings
    s = str(val)
    s = s.replace("\\", "\\\\").replace('"', '\\"')
    s = s.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f"\"{s}\""


if __name__ == "__main__":
    main()

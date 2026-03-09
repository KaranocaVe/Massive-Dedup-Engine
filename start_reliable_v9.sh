#!/bin/bash
export ALGO_VERSION="v9_fast_economy"
export MC_INPUT_TABLE="bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table"
export MF_INSTANCE_NUM="800"
# Try to reuse the cache we JUST built to save time
export CACHE_REUSE="1"
export CACHE_TAG="${CACHE_TAG:-}"

nohup ./Competition/.venv/bin/python Competition/submit_100g_daemon.py > daemon_v9_reliable.log 2>&1 &
echo $! > daemon_v9_reliable.pid

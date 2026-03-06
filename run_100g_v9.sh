#!/bin/bash
export ALGO_VERSION="v9_fast_economy"
export MC_INPUT_TABLE="bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table"
# Save some money: down to 800 instances since we are extremely fast now
export MF_INSTANCE_NUM="800"
export CACHE_REUSE="0"

nohup ./Competition/.venv/bin/python Competition/submit_100g_daemon.py > daemon_v9.log 2>&1 &
echo $! > daemon_v9.pid

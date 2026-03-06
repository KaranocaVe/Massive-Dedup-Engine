#!/bin/bash
export ALGO_VERSION="v10_true_potential"
export MC_INPUT_TABLE="bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table"
export MF_INSTANCE_NUM="1000"
export CACHE_REUSE="0"

nohup ./Competition/.venv/bin/python Competition/submit_100g_daemon.py > daemon_v10.log 2>&1 &
echo $! > daemon_v10.pid

#!/bin/bash
export MC_INPUT_TABLE="bigdata_public_dataset.tianchi_dedup_2025.web_content_input_table"
export MF_INSTANCE_NUM="1000"

# C (Short text)
export SHORT_EDIT_THRESHOLD="0.88"
export SHORT_LSH_NUM_PERM="128"
export SHORT_LSH_BAND_SIZE="4"
export SHORT_LSH_MIN_BAND_VOTES="2"
export SHORT_LSH_NGRAM_N="2"
export SHORT_LSH_BUCKET_TOP_K="8"
export SHORT_LSH_TOP_CANDIDATES="60"

# E (Template)
export TEMPLATE_MIN_COUNT_IN_SAMPLE="10"
export TEMPLATE_MAX="100000"
export BOILERPLATE_HEAD_SEGS="120"
export BOILERPLATE_TAIL_SEGS="120"

# A/B (Long text)
export LONG_VERIFY_JACCARD="1"
export LONG_VERIFY_THRESHOLD="0.85"
export LONG_VERIFY_TOP_CANDIDATES="5"
export MIN_BAND_VOTES="3"

# D (Containment)
export ENABLE_CONTAINMENT="0"

export CACHE_REUSE="0"
export ALGO_VERSION="v4_final_c097"

nohup ./Competition/.venv/bin/python Competition/submit_100g_daemon.py > daemon.log 2>&1 &
echo $! > daemon.pid

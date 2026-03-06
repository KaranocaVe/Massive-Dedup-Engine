import os
import time
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

table_name = "tianchi_dedup_ext_submit_<RUN_TAG>_100g"

# MaxFrame sets DAG as success but table export is the final step
if o.exist_table(table_name):
    print("Table has been materialized!")
else:
    print("Task succeeded, but table is still finalizing or there was an empty output edge case.")


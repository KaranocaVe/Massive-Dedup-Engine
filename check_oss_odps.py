import os
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

try:
    table = o.get_table("tianchi_dedup_ext_submit_<RUN_TAG>_100g")
    print(f"External Table exists.")
    
    # Try to see if it has data/partitions or schema
    print(f"Table schema: {table.schema}")
except Exception as e:
    print(f"External table issue: {e}")


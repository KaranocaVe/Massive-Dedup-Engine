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

try:
    inst = o.run_sql("SHOW TABLES;")
    inst.wait_for_success()
    for record in inst.open_reader():
        if "tianchi_dedup_ext_submit_<RUN_TAG>_100g" in str(record):
            print("FOUND EXTERNAL TABLE IN SQL LIST!")
            break
    else:
        print("SQL list didn't show it either, meaning the DataFrame final save didn't materialize.")
except Exception as e:
    print(f"Error querying: {e}")

from odps import ODPS
from odps.udf import annotate
import os

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

# Check if rapidfuzz is available on MaxFrame python environment
print("Assuming rapidfuzz is available in custom image or we need to add it to requirements.")

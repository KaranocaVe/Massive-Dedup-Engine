import os
import json
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))
session_id = \"<SESSION_ID>\"

inst = o.get_instance(session_id)
task_name = "AnonymousMaxFrameTask"

try:
    # Try to grab the stdout of the master process if possible
    log = inst.get_task_detail(task_name)
    print(log[:500])
except Exception as e:
    print(f"Could not get detail: {e}")

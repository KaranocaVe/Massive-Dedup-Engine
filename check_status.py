import os
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

session_id = \"<SESSION_ID>\"
print(f"Checking session: {session_id}")
try:
    inst = o.get_instance(session_id)
    print(f"Status: {inst.status}")
    if inst.status == inst.Status.TERMINATED:
        print("Tasks:")
        for t, status in inst.get_task_statuses().items():
            print(f"  {t}: {status.status}")
except Exception as e:
    print(f"Error: {e}")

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

try:
    for t in inst.get_task_names():
        print(f"Task: {t}")
        # In MaxFrame, the progress is reported via JSON in the task result or summary
        try:
            status = inst.get_task_statuses()[t]
            print(f"Status: {status.status}")
        except Exception:
            pass
        
        # Let's read the task summary
        try:
            res = inst.get_task_result(t)
            if res:
                print("Task has completed and returned a result.")
                print(res[:200])
        except Exception as e:
            print(f"Result not ready yet. Still running.")
            
except Exception as e:
    print(f"Failed: {e}")


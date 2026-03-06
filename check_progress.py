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
inst = o.get_instance(session_id)

try:
    logview = inst.get_logview_address()
    print(f"Logview available")
except Exception as e:
    pass

for task_name, task_status in inst.get_task_statuses().items():
    print(f"Task {task_name}: {task_status.status}")
    if task_status.status == 'Running':
        try:
            progress = inst.get_task_progress(task_name)
            print(f"Progress object retrieved for {task_name}")
            # Just print the raw summary to see if it's advancing
            print(f"Summary: {progress.get_summary()}")
        except Exception as e:
            print(f"Could not get detail progress: {e}")


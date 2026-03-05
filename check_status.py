import os
import sys
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

session_id = \"<SESSION_ID>\"
try:
    instance = o.get_instance(session_id)
    status = instance.status
    print(f"Instance Status: {status}")
    
    if str(status) == "Instance.Status.RUNNING":
        task_statuses = instance.get_task_statuses()
        task_name = next(iter(task_statuses.keys()), None)
        if task_name:
            detail2 = instance.get_task_detail2(task_name)
            dags = detail2.get("dags", {})
            for dag_id, dag_info in dags.items():
                progress = dag_info.get("progress", 0)
                dag_status = dag_info.get("status", "UNKNOWN")
                print(f"DAG {dag_id} Status: {dag_status}, Progress: {progress}%")
                
                subdags = dag_info.get("subdags", [])
                sub_counts = {}
                for sd in subdags:
                    st = sd.get("status", "UNKNOWN")
                    sub_counts[st] = sub_counts.get(st, 0) + 1
                print(f"  Subdags: {sub_counts}")
except Exception as e:
    print(f"Error checking status: {e}")

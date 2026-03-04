import os
import sys
from odps import ODPS
from pprint import pprint

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))
try:
    instance = o.get_instance("20260304072219967gsthlgt8k4i")
    status = instance.status
    print(f"Status: {status}")
    if status == "RUNNING":
        task_statuses = instance.get_task_statuses()
        task_name = next(iter(task_statuses.keys()), None)
        if task_name:
            d2 = instance.get_task_detail2(task_name)
            dags = d2.get("dags", {})
            for dag_id, dag in dags.items():
                print(f"DAG {dag_id}: status={dag.get('status')}, progress={dag.get('progress')}")
except Exception as e:
    print(f"Error: {e}")

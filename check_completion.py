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
    instance = o.get_instance("20260304092309752gmkzz7mdgg9")
    status = instance.status
    print(f"Status: {status}")
    if str(status) == "Instance.Status.TERMINATED":
        task_statuses = instance.get_task_statuses()
        task_name = next(iter(task_statuses.keys()), None)
        if task_name:
            detail2 = instance.get_task_detail2(task_name)
            dags = detail2.get("dags", {})
            failed = []
            for dag_id, dag_info in dags.items():
                if dag_info.get("status", "UNKNOWN") == "FAILED":
                    failed.append(dag_id)
            if failed:
                print(f"Failed DAGs: {failed}")
            else:
                print("All DAGs succeeded!")
except Exception as e:
    print(f"Error checking status: {e}")

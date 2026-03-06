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
    task_name = "AnonymousMaxFrameTask"
    detail = inst.get_task_detail(task_name)
    if detail:
        try:
            parsed = json.loads(detail)
            print(f"Nodes total: {len(parsed)}")
            print(f"Sample node data:")
            print(json.dumps(parsed[0] if parsed else {}, indent=2))
        except:
            print(f"Detail string: {detail[:500]}")
except Exception as e:
    print(f"Failed: {e}")


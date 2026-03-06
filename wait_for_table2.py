import os


env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

print("Checking ODPS resources again via python instead of OSS2")

from odps import ODPS
o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

session_id = \"<SESSION_ID>\"
inst = o.get_instance(session_id)

print(f"Final Instance Status: {inst.status}")

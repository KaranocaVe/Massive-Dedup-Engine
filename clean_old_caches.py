import os
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(env["MC_ACCESS_ID"], env["MC_ACCESS_KEY"], project=env["MC_PROJECT"], endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api"))

current_cache_tag = \"<CACHE_TAG>\"
current_ext_table = "tianchi_dedup_ext_submit_<RUN_TAG>_100g"

tables_to_delete = []
for table in o.list_tables():
    name = table.name
    # Clean old cache tags
    if name.startswith("tianchi_dedup_cache_") and current_cache_tag not in name:
        tables_to_delete.append(name)
    # Clean old submission result external tables (except the current one)
    elif name.startswith("tianchi_dedup_ext_submit_") and name != current_ext_table:
        tables_to_delete.append(name)

print(f"Planning to delete {len(tables_to_delete)} old tables...")
for t in tables_to_delete:
    try:
        o.delete_table(t, if_exists=True)
        print(f"DELETED: {t}")
    except Exception as e:
        print(f"FAILED to delete {t}: {e}")

print("Cleanup finished.")

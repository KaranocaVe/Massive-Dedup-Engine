import os
from odps import ODPS

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

o = ODPS(
    env["MC_ACCESS_ID"], 
    env["MC_ACCESS_KEY"], 
    project=env["MC_PROJECT"], 
    endpoint=env.get("MC_ENDPOINT", "https://service.cn-chengdu.maxcompute.aliyun.com/api")
)

# Find all tables starting with tianchi_dedup_cache_
print("Scanning for cache tables...")
tables_to_drop = []
for t in o.list_tables(prefix="tianchi_dedup_cache_"):
    tables_to_drop.append(t.name)

print(f"Found {len(tables_to_drop)} cache tables to drop.")

for table_name in tables_to_drop:
    try:
        o.delete_table(table_name)
        print(f"Dropped: {table_name}")
    except Exception as e:
        print(f"Failed to drop {table_name}: {e}")

print("Cache cleanup complete.")

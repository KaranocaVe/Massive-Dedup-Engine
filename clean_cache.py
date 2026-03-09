from repo_env import make_odps, merged_env


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

dry_run = env.get("DRY_RUN", "1").lower() not in {"0", "false", "no"}

print("Scanning for cache tables...")
tables_to_drop = [table.name for table in o.list_tables(prefix="tianchi_dedup_cache_")]

print(f"Found {len(tables_to_drop)} cache tables to drop.")

for table_name in tables_to_drop:
    try:
        if dry_run:
            print(f"DRY RUN: would drop {table_name}")
        else:
            o.delete_table(table_name)
            print(f"Dropped: {table_name}")
    except Exception as e:
        print(f"Failed to drop {table_name}: {e}")

print("Cache cleanup complete.")

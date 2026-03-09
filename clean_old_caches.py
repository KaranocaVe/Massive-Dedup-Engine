from repo_env import make_odps, merged_env, resolve_external_table_name


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

current_cache_tag = (env.get("CACHE_TAG") or "").strip()
current_ext_table = (env.get("CURRENT_EXT_TABLE") or "").strip()
external_prefix = (env.get("OSS_EXTERNAL_TABLE_PREFIX") or "tianchi_dedup_ext_submit").strip()
dry_run = env.get("DRY_RUN", "1").lower() not in {"0", "false", "no"}

if not current_ext_table and (env.get("RUN_TAG") or "").strip():
    current_ext_table = resolve_external_table_name(env)

tables_to_delete = []
for table in o.list_tables():
    name = table.name
    if current_cache_tag and name.startswith("tianchi_dedup_cache_") and current_cache_tag not in name:
        tables_to_delete.append(name)
    elif current_ext_table and name.startswith(f"{external_prefix}_") and name != current_ext_table:
        tables_to_delete.append(name)

print(f"Planning to delete {len(tables_to_delete)} old tables...")
for table_name in tables_to_delete:
    try:
        if dry_run:
            print(f"DRY RUN: would delete {table_name}")
        else:
            o.delete_table(table_name, if_exists=True)
            print(f"DELETED: {table_name}")
    except Exception as e:
        print(f"FAILED to delete {table_name}: {e}")

print("Cleanup finished.")

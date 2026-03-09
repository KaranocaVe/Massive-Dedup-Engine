from repo_env import make_odps, merged_env, resolve_external_table_name


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")
table_name = resolve_external_table_name(env)

try:
    inst = o.run_sql("SHOW TABLES;")
    inst.wait_for_success()
    for record in inst.open_reader():
        if table_name in str(record):
            print("FOUND EXTERNAL TABLE IN SQL LIST!")
            break
    else:
        print("SQL list didn't show it either, meaning the DataFrame final save didn't materialize.")
except Exception as e:
    print(f"Error querying: {e}")

from repo_env import make_odps, merged_env, resolve_external_table_name


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

table_name = resolve_external_table_name(env)

if o.exist_table(table_name):
    print("Table has been materialized!")
else:
    print("Task succeeded, but table is still finalizing or there was an empty output edge case.")

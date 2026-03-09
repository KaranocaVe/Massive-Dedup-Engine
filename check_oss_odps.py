from repo_env import make_odps, merged_env, resolve_external_table_name


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

try:
    table = o.get_table(resolve_external_table_name(env))
    print("External Table exists.")
    print(f"Table schema: {table.schema}")
except Exception as e:
    print(f"External table issue: {e}")

from repo_env import make_odps, merged_env


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

resource_name = "dedup_engine.py"
if o.exist_resource(resource_name):
    o.delete_resource(resource_name)
    print(f"Deleted existing resource {resource_name}")

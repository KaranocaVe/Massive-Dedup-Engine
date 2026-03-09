from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")
instance = o.get_instance(resolve_session_id(env))

print("Logview URL:")
print(instance.get_logview_address())

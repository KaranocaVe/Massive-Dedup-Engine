from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()

print("Checking ODPS resources again via python instead of OSS2")

o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

session_id = resolve_session_id(env)
inst = o.get_instance(session_id)

print(f"Final Instance Status: {inst.status}")

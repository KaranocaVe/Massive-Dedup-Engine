from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")
session_id = resolve_session_id(env)

inst = o.get_instance(session_id)
task_name = "AnonymousMaxFrameTask"

try:
    log = inst.get_task_detail(task_name)
    print(log[:500])
except Exception as e:
    print(f"Could not get detail: {e}")

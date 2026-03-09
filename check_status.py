from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

session_id = resolve_session_id(env)
print(f"Checking session: {session_id}")
try:
    inst = o.get_instance(session_id)
    print(f"Status: {inst.status}")
    if inst.status == inst.Status.TERMINATED:
        print("Tasks:")
        for task_name, status in inst.get_task_statuses().items():
            print(f"  {task_name}: {status.status}")
except Exception as e:
    print(f"Error: {e}")

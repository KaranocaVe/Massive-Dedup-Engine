from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

session_id = resolve_session_id(env)
inst = o.get_instance(session_id)

try:
    inst.get_logview_address()
    print("Logview available")
except Exception:
    pass

for task_name, task_status in inst.get_task_statuses().items():
    print(f"Task {task_name}: {task_status.status}")
    if task_status.status == "Running":
        try:
            progress = inst.get_task_progress(task_name)
            print(f"Progress object retrieved for {task_name}")
            print(f"Summary: {progress.get_summary()}")
        except Exception as e:
            print(f"Could not get detail progress: {e}")

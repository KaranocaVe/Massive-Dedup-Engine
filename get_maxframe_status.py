from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

session_id = resolve_session_id(env)
inst = o.get_instance(session_id)

try:
    for task_name in inst.get_task_names():
        print(f"Task: {task_name}")
        try:
            status = inst.get_task_statuses()[task_name]
            print(f"Status: {status.status}")
        except Exception:
            pass

        try:
            result = inst.get_task_result(task_name)
            if result:
                print("Task has completed and returned a result.")
                print(result[:200])
        except Exception:
            print("Result not ready yet. Still running.")
except Exception as e:
    print(f"Failed: {e}")

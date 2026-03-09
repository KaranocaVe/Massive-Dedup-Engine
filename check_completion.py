from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

try:
    instance = o.get_instance(resolve_session_id(env))
    status = instance.status
    print(f"Status: {status}")
    if str(status) == "Instance.Status.TERMINATED":
        task_statuses = instance.get_task_statuses()
        task_name = next(iter(task_statuses.keys()), None)
        if task_name:
            detail2 = instance.get_task_detail2(task_name)
            dags = detail2.get("dags", {})
            failed = []
            for dag_id, dag_info in dags.items():
                if dag_info.get("status", "UNKNOWN") == "FAILED":
                    failed.append(dag_id)
            if failed:
                print(f"Failed DAGs: {failed}")
            else:
                print("All DAGs succeeded!")
except Exception as e:
    print(f"Error checking status: {e}")

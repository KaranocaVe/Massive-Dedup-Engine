import json

from repo_env import make_odps, merged_env, resolve_session_id


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

session_id = resolve_session_id(env)
inst = o.get_instance(session_id)

try:
    task_name = "AnonymousMaxFrameTask"
    detail = inst.get_task_detail(task_name)
    if detail:
        try:
            parsed = json.loads(detail)
            print(f"Nodes total: {len(parsed)}")
            print("Sample node data:")
            print(json.dumps(parsed[0] if parsed else {}, indent=2))
        except Exception:
            print(f"Detail string: {detail[:500]}")
except Exception as e:
    print(f"Failed: {e}")

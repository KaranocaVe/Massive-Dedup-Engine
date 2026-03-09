from repo_env import make_odps, merged_env


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

for instance in o.list_instances(status="Running"):
    print(f"Stopping instance {instance.id}")
    instance.stop()

print("All running instances stopped.")

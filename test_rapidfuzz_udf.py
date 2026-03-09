from odps.udf import annotate

from repo_env import make_odps, merged_env


env = merged_env()
o = make_odps(env, default_endpoint="https://service.cn-chengdu.maxcompute.aliyun.com/api")

print("Assuming rapidfuzz is available in custom image or we need to add it to requirements.")

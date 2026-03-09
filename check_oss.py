import oss2

from repo_env import merged_env, require_value, resolve_oss_prefix


env = merged_env()

access_id = env.get("OSS_ACCESS_ID") or env.get("MC_ACCESS_ID")
access_key = env.get("OSS_ACCESS_KEY") or env.get("MC_ACCESS_KEY")
region = (env.get("OSS_REGION") or "cn-chengdu").strip()
bucket_name = require_value("OSS_BUCKET", env.get("OSS_BUCKET"))

auth = oss2.Auth(
    require_value("OSS_ACCESS_ID or MC_ACCESS_ID", access_id),
    require_value("OSS_ACCESS_KEY or MC_ACCESS_KEY", access_key),
)
bucket = oss2.Bucket(auth, f"http://oss-{region}.aliyuncs.com", bucket_name)

prefix = resolve_oss_prefix(env)
print(f"Checking OSS prefix: {prefix}")

count = 0
for _ in oss2.ObjectIterator(bucket, prefix=prefix):
    count += 1
    if count > 5:
        break

print(f"Found files in OSS: {count > 0} (count >= {count})")

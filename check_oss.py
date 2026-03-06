import os
import oss2

env = {}
with open(".env", "r") as f:
    for line in f:
        if "=" in line:
            k, v = line.strip().split("=", 1)
            env[k] = v

auth = oss2.Auth(env["OSS_ACCESS_ID"], env["OSS_ACCESS_KEY"])
bucket = oss2.Bucket(auth, "http://oss-cn-chengdu.aliyuncs.com", env["OSS_BUCKET"])

prefix = "dedup_result/submit_run_<RUN_TAG>_100g/"
print(f"Checking OSS prefix: {prefix}")

count = 0
for _ in oss2.ObjectIterator(bucket, prefix=prefix):
    count += 1
    if count > 5:
        break

print(f"Found files in OSS: {count > 0} (count >= {count})")

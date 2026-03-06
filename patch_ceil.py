import re

with open("Competition/dedup_engine.py", "r") as f:
    content = f.read()

# Replace math.ceil with floor and add 1e-9
content = re.sub(
    r"int\(math\.ceil\(\(1\.0 - thresh\) \* max_len\)\)",
    r"int((1.0 - thresh) * max_len + 1e-9)",
    content
)
content = re.sub(
    r"int\(np\.ceil\(\(1\.0 - thresh\) \* max_len\)\)",
    r"int((1.0 - thresh) * max_len + 1e-9)",
    content
)

with open("Competition/dedup_engine.py", "w") as f:
    f.write(content)

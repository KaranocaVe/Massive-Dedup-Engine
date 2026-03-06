import re

with open("Competition/dedup_engine.py", "r") as f:
    content = f.read()

# Make the LSH UDTF request rapidfuzz
content = content.replace('@with_python_requirements("xxhash")', '@with_python_requirements("xxhash", "rapidfuzz")')

with open("Competition/dedup_engine.py", "w") as f:
    f.write(content)

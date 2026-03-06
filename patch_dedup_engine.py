import re

with open("Competition/dedup_engine.py", "r") as f:
    content = f.read()

# Replace _levenshtein_distance_banded inside dedup_engine.py with rapidfuzz if available
replacement = """def _levenshtein_distance_banded(a: str, b: str, max_dist: int) -> int:
    try:
        from rapidfuzz.distance import Levenshtein
        return Levenshtein.distance(a, b, score_cutoff=max_dist)
    except ImportError:
        if a == b:
            return 0
        if len(a) < len(b):
            a, b = b, a
        if len(a) - len(b) > max_dist:
            return max_dist + 1
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, start=1):
            cur = [i]
            row_min = cur[0]
            for j, cb in enumerate(b, start=1):
                cost = 0 if ca == cb else 1
                v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
                cur.append(v)
                if v < row_min:
                    row_min = v
            if row_min > max_dist:
                return max_dist + 1
            prev = cur
        return prev[-1]
"""

content = re.sub(
    r"def _levenshtein_distance_banded\(a: str, b: str, max_dist: int\) -> int:.*?(?=\n\n\n|\n\n@with_resource_libraries)",
    replacement,
    content,
    flags=re.DOTALL
)

with open("Competition/dedup_engine.py", "w") as f:
    f.write(content)

import time
import random
import string
from rapidfuzz.distance import Levenshtein

def _levenshtein_distance_banded(a: str, b: str, max_dist: int) -> int:
    if a == b: return 0
    if len(a) < len(b): a, b = b, a
    if len(a) - len(b) > max_dist: return max_dist + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        row_min = cur[0]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(v)
            if v < row_min: row_min = v
        if row_min > max_dist: return max_dist + 1
        prev = cur
    return prev[-1]

def benchmark():
    pairs = []
    for _ in range(10000):
        len_a = random.randint(50, 150)
        len_b = len_a + random.randint(-10, 10)
        a = "".join(random.choices(string.ascii_lowercase, k=len_a))
        # Create b with some edits
        b_list = list(a)
        for _ in range(random.randint(0, 30)):
            op = random.randint(0, 2)
            idx = random.randint(0, len(b_list)-1)
            if op == 0: b_list[idx] = random.choice(string.ascii_lowercase)
            elif op == 1: b_list.insert(idx, random.choice(string.ascii_lowercase))
            elif op == 2 and len(b_list) > 1: b_list.pop(idx)
        b = "".join(b_list)
        max_dist = random.randint(10, 40)
        pairs.append((a, b, max_dist))

    t0 = time.time()
    for a, b, max_dist in pairs:
        _levenshtein_distance_banded(a, b, max_dist)
    t1 = time.time()
    print(f"Banded Pure Python: {t1-t0:.4f}s")

    t0 = time.time()
    for a, b, max_dist in pairs:
        Levenshtein.distance(a, b, score_cutoff=max_dist)
    t1 = time.time()
    print(f"Rapidfuzz C++: {t1-t0:.4f}s")

benchmark()

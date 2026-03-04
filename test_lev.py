def _levenshtein_distance_banded(a: str, b: str, max_dist: int) -> int:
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

from rapidfuzz.distance import Levenshtein
def test_pair(a, b, max_dist):
    my = _levenshtein_distance_banded(a, b, max_dist)
    true = Levenshtein.distance(a, b)
    print(f"a: {a}, b: {b}, max_dist: {max_dist}, my: {my}, true: {true}")
    if (my <= max_dist) != (true <= max_dist):
        print("MISMATCH!")

test_pair("abcde", "abXde", 1)
test_pair("abcde", "aXcXde", 2)
test_pair("abcde", "aXXXXde", 2)
test_pair("abcdefghij", "abXXXXghij", 3)
import random
import string
def fuzz(n):
    for _ in range(n):
        a = "".join(random.choices(string.ascii_lowercase, k=random.randint(5, 50)))
        b = "".join(random.choices(string.ascii_lowercase, k=random.randint(5, 50)))
        max_dist = random.randint(1, 20)
        my = _levenshtein_distance_banded(a, b, max_dist)
        true = Levenshtein.distance(a, b)
        if (my <= max_dist) != (true <= max_dist):
            print(f"FAILED! a: {a}, b: {b}, max_dist: {max_dist}, my: {my}, true: {true}")
            return
    print("All fuzzy tests passed!")
fuzz(50000)

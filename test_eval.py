def edit_similarity(s1: str, s2: str) -> float:
    from rapidfuzz.distance import Levenshtein
    max_len = max(len(s1), len(s2))
    if max_len == 0:
        return 1.0
    return 1.0 - Levenshtein.distance(s1, s2) / max_len

def our_thresh(M, thresh):
    return int((1.0 - thresh) * M + 1e-9)

def test_it():
    import random, string
    from rapidfuzz.distance import Levenshtein
    thresh = 0.8
    errors = 0
    for M in range(1, 200):
        for dist in range(0, M+1):
            true_sim = 1.0 - dist / M
            is_valid = true_sim >= thresh
            
            our_dist = our_thresh(M, thresh)
            our_valid = dist <= our_dist
            
            if is_valid != our_valid:
                print(f"ERROR: M={M}, dist={dist}, true_sim={true_sim:.4f}, valid={is_valid}, our_dist={our_dist}, our_valid={our_valid}")
                errors += 1
    if errors == 0:
        print("PERFECT MATCH")

test_it()

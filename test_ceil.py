import math

def edit_similarity(s1_len, s2_len, dist):
    max_len = max(s1_len, s2_len)
    if max_len == 0: return 1.0
    return 1.0 - dist / max_len

thresh = 0.8
for M in range(1, 20):
    ceil_dist = int(math.ceil((1.0 - thresh) * M))
    floor_dist = int(math.floor((1.0 - thresh) * M + 1e-9))
    
    ceil_sim = edit_similarity(M, M, ceil_dist)
    floor_sim = edit_similarity(M, M, floor_dist)
    
    print(f"Len: {M:2}, Ceil: {ceil_dist:2} (Sim: {ceil_sim:.3f}), Floor: {floor_dist:2} (Sim: {floor_sim:.3f})")


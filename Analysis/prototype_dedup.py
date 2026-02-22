#!/usr/bin/env python3
"""Local prototype for Massive Dedup Engine.

Samples JSONL shards under ./data/ and runs a lightweight MinHash+LSH
prototype aligned with the competition spec (character n-grams).

Use this for local exploration / parameter tuning before porting the
same ideas to MaxFrame (Competition/dedup_starter.ipynb).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np

try:
    import xxhash  # type: ignore
except Exception:  # pragma: no cover
    xxhash = None

try:
    from rapidfuzz.distance import Levenshtein as _rf_levenshtein  # type: ignore
except Exception:  # pragma: no cover
    _rf_levenshtein = None


WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x00", " ")
    text = WS_RE.sub(" ", text)
    return text.strip()


def levenshtein_distance(a: str, b: str) -> int:
    if _rf_levenshtein is not None:
        return int(_rf_levenshtein.distance(a, b))
    # Fallback DP (O(mn)) for short strings only.
    m, n = len(a), len(b)
    if m == 0:
        return n
    if n == 0:
        return m
    prev = list(range(n + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            ins = cur[j - 1] + 1
            dele = prev[j] + 1
            sub = prev[j - 1] + (ca != cb)
            cur.append(min(ins, dele, sub))
        prev = cur
    return prev[-1]


def edit_similarity(a: str, b: str) -> float:
    a = normalize_text(a)
    b = normalize_text(b)
    m = max(len(a), len(b))
    if m == 0:
        return 1.0
    return 1.0 - levenshtein_distance(a, b) / m


def _pow_u64(base: np.uint64, exp: int) -> np.uint64:
    # Compute under uint64 overflow ring, but avoid numpy overflow warnings.
    mask = (1 << 64) - 1
    out = 1
    b = int(base)
    for _ in range(exp):
        out = (out * b) & mask
    return np.uint64(out)


@dataclass
class PolyHasher:
    n: int = 5
    base: int = 1315423911
    max_chars: int = 200_000
    _base_u64: np.uint64 = field(init=False)
    _pows: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.n < 1:
            raise ValueError("n must be >= 1")
        self._base_u64 = np.uint64(self.base)
        self._pows = np.array(
            [_pow_u64(self._base_u64, self.n - 1 - i) for i in range(self.n)],
            dtype=np.uint64,
        )

    def hashes(self, text: str) -> np.ndarray:
        t = normalize_text(text)
        if self.max_chars and len(t) > self.max_chars:
            keep = self.max_chars // 2
            t = t[:keep] + " " + t[-keep:]
        if len(t) < self.n:
            return np.empty(0, dtype=np.uint64)
        codepoints = np.frombuffer(t.encode("utf-32le"), dtype=np.uint32).astype(
            np.uint64, copy=False
        )
        L = codepoints.shape[0]
        out_len = L - self.n + 1
        out = np.zeros(out_len, dtype=np.uint64)
        for i in range(self.n):
            out += codepoints[i : i + out_len] * self._pows[i]
        return out


@dataclass
class MinHasher:
    num_perm: int = 128
    seed: int = 42
    _a: np.ndarray = field(init=False, repr=False)
    _b: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.num_perm <= 0:
            raise ValueError("num_perm must be > 0")
        rng = np.random.RandomState(self.seed)
        mersenne_prime = np.uint64((1 << 61) - 1)
        self._a = rng.randint(1, mersenne_prime, size=self.num_perm, dtype=np.uint64)
        self._b = rng.randint(0, mersenne_prime, size=self.num_perm, dtype=np.uint64)

    def signature(self, hashes_u64: np.ndarray) -> np.ndarray | None:
        if hashes_u64.size == 0:
            return None

        max_hash = np.uint64((1 << 32) - 1)
        mersenne_prime = np.uint64((1 << 61) - 1)
        h = (hashes_u64 & max_hash).astype(np.uint64, copy=False)

        min_hashes = np.full(self.num_perm, max_hash, dtype=np.uint64)
        chunk_size = 1024
        for i in range(0, h.size, chunk_size):
            chunk = h[i : i + chunk_size]
            p_hashes = ((np.outer(chunk, self._a) + self._b) % mersenne_prime) & max_hash
            min_hashes = np.minimum(min_hashes, p_hashes.min(axis=0))

        return min_hashes.astype(np.uint32, copy=False)

    @staticmethod
    def jaccard_est(sig1: np.ndarray, sig2: np.ndarray) -> float:
        return float(np.mean(sig1 == sig2))


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        p = self.parent
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union_min_root(self, a: int, b: int) -> int:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return ra
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        return ra


def exact_char_ngrams(text: str, n: int = 5) -> set[str]:
    t = normalize_text(text)
    if len(t) < n:
        return {t} if t else set()
    return {t[i : i + n] for i in range(len(t) - n + 1)}


def exact_jaccard(a: str, b: str, n: int = 5) -> float:
    sa = exact_char_ngrams(a, n)
    sb = exact_char_ngrams(b, n)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def exact_containment(child: str, parent: str, n: int = 5) -> float:
    sc = exact_char_ngrams(child, n)
    sp = exact_char_ngrams(parent, n)
    if not sc:
        return 1.0
    return len(sc & sp) / len(sc)


def iter_sample_docs(
    files: list[Path], *, docs_per_file: int, seed: int
) -> Iterable[tuple[str, str]]:
    rnd = random.Random(seed)
    for fp in files:
        reservoir: list[tuple[str, str]] = []
        seen = 0
        with fp.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line, strict=False)
                except Exception:
                    continue
                doc_id = obj.get("doc_id")
                content = obj.get("content")
                if not isinstance(doc_id, str) or not isinstance(content, str):
                    continue

                seen += 1
                if len(reservoir) < docs_per_file:
                    reservoir.append((doc_id, content))
                else:
                    j = rnd.randint(0, seen - 1)
                    if j < docs_per_file:
                        reservoir[j] = (doc_id, content)
        yield from reservoir


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data", help="Directory with part-*.jsonl")
    ap.add_argument("--num-files", type=int, default=6)
    ap.add_argument("--docs-per-file", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--ngram", type=int, default=5)
    ap.add_argument("--num-perm", type=int, default=128)
    ap.add_argument("--band-size", type=int, default=4)
    ap.add_argument("--sim-threshold", type=float, default=0.80)
    ap.add_argument("--short-threshold", type=float, default=0.80)
    ap.add_argument("--short-len", type=int, default=200)
    ap.add_argument("--top-lines", type=int, default=0)
    ap.add_argument("--max-check", type=int, default=2000)
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    files = sorted(data_dir.glob("part-*.jsonl"))
    if not files:
        raise SystemExit(f"no jsonl shards found in {data_dir.resolve()}")

    rnd = random.Random(args.seed)
    sel = [files[i] for i in sorted(rnd.sample(range(len(files)), min(args.num_files, len(files))))]
    docs = list(iter_sample_docs(sel, docs_per_file=args.docs_per_file, seed=args.seed))
    print(f"sampled docs: {len(docs)} from {len(sel)} files")

    lengths = [len(c) for _, c in docs]
    q = sorted(lengths)
    print(
        "len min/median/p90/p99/max:",
        q[0],
        statistics.median(q),
        q[int(0.90 * len(q))],
        q[int(0.99 * len(q))],
        q[-1],
    )
    short = sum(1 for x in lengths if x < args.short_len)
    print(f"short(<{args.short_len}): {short} ({short/len(lengths):.2%})")

    if args.top_lines > 0:
        line_ctr: Counter[str] = Counter()
        for _, content in docs:
            for raw in content.split("\n")[:80]:
                s = WS_RE.sub(" ", raw.strip())
                if 20 <= len(s) <= 200:
                    line_ctr[s] += 1
        print(f"top {args.top_lines} frequent lines (sample):")
        for s, c in line_ctr.most_common(args.top_lines):
            print(f"{c:>6}  {s[:160]}")

    minhasher = MinHasher(num_perm=args.num_perm, seed=args.seed)
    if args.num_perm % args.band_size != 0:
        raise SystemExit("--num-perm must be divisible by --band-size")
    num_bands = args.num_perm // args.band_size

    # Use char n-gram hashing for signatures.
    hasher = PolyHasher(n=args.ngram)

    sigs: list[np.ndarray | None] = []
    for _, content in docs:
        sigs.append(minhasher.signature(hasher.hashes(content)))

    # LSH buckets: (band_idx, band_hash) -> doc indices
    buckets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, sig in enumerate(sigs):
        if sig is None:
            continue
        sig_bytes = sig.tobytes()
        for b in range(num_bands):
            start = b * args.band_size * 4
            end = (b + 1) * args.band_size * 4
            band_bytes = sig_bytes[start:end]
            if xxhash is not None:
                keyh = int(xxhash.xxh64_intdigest(band_bytes))
            else:
                keyh = hash(band_bytes)
            buckets[(b, keyh)].append(i)

    uf = UnionFind(len(docs))
    edges = 0
    checked_pairs: list[tuple[int, int]] = []

    for nodes in buckets.values():
        if len(nodes) <= 1:
            continue
        rep = min(nodes)
        rep_sig = sigs[rep]
        if rep_sig is None:
            continue
        for j in nodes:
            if j == rep:
                continue
            sj = sigs[j]
            if sj is None:
                continue
            sim = MinHasher.jaccard_est(rep_sig, sj)
            thr = args.sim_threshold
            if lengths[j] < args.short_len or lengths[rep] < args.short_len:
                thr = args.short_threshold
            if sim >= thr:
                uf.union_min_root(rep, j)
                edges += 1
                if len(checked_pairs) < args.max_check:
                    checked_pairs.append((rep, j))

    roots = [uf.find(i) for i in range(len(docs))]
    num_components = len(set(roots))
    print(f"LSH buckets: {len(buckets)}; edges kept: {edges}; components: {num_components}")

    # Select representative as max-length doc per component.
    best: dict[int, int] = {}
    for i, r in enumerate(roots):
        cur = best.get(r)
        if cur is None or lengths[i] > lengths[cur] or (lengths[i] == lengths[cur] and i < cur):
            best[r] = i
    kept = set(best.values())
    print(f"kept docs (1 per component): {len(kept)}; removed: {len(docs) - len(kept)}")

    # Sanity-check some candidate pairs with exact metrics from the spec.
    jac: list[float] = []
    cont: list[float] = []
    edit: list[float] = []
    for rep, j in checked_pairs:
        a = docs[rep][1]
        b = docs[j][1]
        if max(len(a), len(b)) < args.short_len:
            edit.append(edit_similarity(a, b))
        else:
            jac.append(exact_jaccard(a, b, n=5))
            if len(a) <= len(b):
                cont.append(exact_containment(a, b, n=5))
            else:
                cont.append(exact_containment(b, a, n=5))

    def summarize(name: str, values: list[float], thr: float) -> None:
        if not values:
            return
        s = sorted(values)
        hit = sum(1 for v in values if v >= thr)
        print(
            f"{name} n={len(values)} >= {thr:.2f}: {hit/len(values):.2%} | "
            f"min/med/p10/p90={s[0]:.3f}/{statistics.median(s):.3f}/{s[int(0.1*len(s))]:.3f}/{s[int(0.9*len(s))]:.3f}"
        )

    summarize("exact_jaccard(5)", jac, 0.80)
    summarize("exact_containment(5)", cont, 0.90)
    summarize("edit_sim", edit, 0.80)


if __name__ == "__main__":
    main()

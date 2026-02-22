from __future__ import annotations

import math
import html
import os
import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import xxhash

try:
    from rapidfuzz.distance import Levenshtein as _rf_levenshtein  # type: ignore
except Exception:  # pragma: no cover
    _rf_levenshtein = None

try:
    import numba as _nb  # type: ignore
except Exception:  # pragma: no cover
    _nb = None

_WS_RE = re.compile(r"\s+")
_SHORT_KEY_RE = re.compile(r"[^\w]+", flags=re.UNICODE)


def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = html.unescape(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x00", " ")
    return text


def _normalize_for_lines(line: str) -> str:
    line = line.strip()
    if not line:
        return ""
    return _WS_RE.sub(" ", line)


def _normalize_for_signature(text: str) -> str:
    text = _normalize_text(text)
    return text.strip()


def _short_dedup_key(text: str) -> str:
    text = _normalize_text(text).lower()
    # Remove all whitespace; keep word characters (unicode letters/digits) only.
    text = _WS_RE.sub("", text)
    key = _SHORT_KEY_RE.sub("", text)
    if key:
        return key
    # Fallback for punctuation / symbol-only short texts: bucket by length to avoid huge groups.
    return f"__empty__{len(text) // 8}"


def _edit_similarity(a: str, b: str) -> float:
    max_len = max(len(a), len(b))
    if max_len == 0:
        return 1.0
    if _rf_levenshtein is not None:
        dist = int(_rf_levenshtein.distance(a, b))
        return 1.0 - dist / max_len

    # Fallback: two-row DP (O(mn)) with early length-diff guard.
    if abs(len(a) - len(b)) > max_len:
        return 0.0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost))
        prev = cur
    return 1.0 - prev[-1] / max_len


def _pow_u64(base: int, exp: int) -> np.uint64:
    mask = (1 << 64) - 1
    out = 1
    for _ in range(exp):
        out = (out * base) & mask
    return np.uint64(out)


def _poly_pows(n: int, base: int = 1315423911) -> np.ndarray:
    return np.array([_pow_u64(base, n - 1 - i) for i in range(n)], dtype=np.uint64)


def _char_ngram_hashes(text: str, *, n: int, pows: np.ndarray, max_chars: int) -> np.ndarray:
    t = _normalize_for_signature(text)
    if max_chars and len(t) > max_chars:
        keep = max_chars // 2
        t = t[:keep] + " " + t[-keep:]
    if len(t) < n:
        return np.empty(0, dtype=np.uint64)
    codepoints = np.frombuffer(t.encode("utf-32le"), dtype=np.uint32).astype(
        np.uint64, copy=False
    )
    L = codepoints.shape[0]
    out_len = L - n + 1
    out = np.zeros(out_len, dtype=np.uint64)
    for i in range(n):
        out += codepoints[i : i + out_len] * pows[i]
    return out


def _mix64(x: np.ndarray) -> np.ndarray:
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def _minhash_signature_mixed(
    mixed_u64: np.ndarray,
    *,
    perm_a: np.ndarray,
    perm_b: np.ndarray,
) -> np.ndarray | None:
    """MinHash signature from already-mixed (diffused) uint64 hashes."""
    if mixed_u64.size == 0:
        return None
    max_u64 = np.uint64(0xFFFFFFFFFFFFFFFF)
    min_hashes = np.full(perm_a.shape[0], max_u64, dtype=np.uint64)
    chunk_size = 2048
    for i in range(0, mixed_u64.size, chunk_size):
        chunk = mixed_u64[i : i + chunk_size]
        p_hashes = np.outer(chunk, perm_a) + perm_b
        min_hashes = np.minimum(min_hashes, p_hashes.min(axis=0))
    return min_hashes


def _simhash64_from_mixed(
    mixed_u64: np.ndarray,
    *,
    sample_bits: int,
    max_samples: int,
) -> np.uint64:
    """Compute a 64-bit SimHash from mixed uint64 shingles (optionally sampled)."""
    if mixed_u64.size == 0:
        return np.uint64(0)

    if sample_bits > 0:
        mask = np.uint64((1 << int(sample_bits)) - 1)
        sampled = mixed_u64[(mixed_u64 & mask) == np.uint64(0)]
    else:
        sampled = mixed_u64

    if sampled.size == 0:
        sampled = mixed_u64

    if max_samples > 0 and sampled.size > max_samples:
        sampled = sampled[: max_samples]

    bit_idx = np.arange(64, dtype=np.uint64)
    bits = ((sampled[:, None] >> bit_idx) & np.uint64(1)).astype(np.int16, copy=False)
    # bits in {0,1} -> signed votes in {-1,+1}
    votes = bits.sum(axis=0).astype(np.int32, copy=False) * 2 - int(sampled.shape[0])

    out = np.uint64(0)
    for i in range(64):
        if votes[i] > 0:
            out |= np.uint64(1) << np.uint64(i)
    return out


def _hamming_u64(a: np.uint64, b: np.uint64) -> int:
    return int(int(a ^ b).bit_count())


def _make_permutations(num_perm: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    a = rng.integers(0, 1 << 64, size=num_perm, dtype=np.uint64) | np.uint64(1)
    b = rng.integers(0, 1 << 64, size=num_perm, dtype=np.uint64)
    return a.astype(np.uint64, copy=False), b.astype(np.uint64, copy=False)


def _minhash_signature(
    hashes_u64: np.ndarray,
    *,
    perm_a: np.ndarray,
    perm_b: np.ndarray,
) -> np.ndarray | None:
    if hashes_u64.size == 0:
        return None
    h = _mix64(hashes_u64.astype(np.uint64, copy=False))
    return _minhash_signature_mixed(h, perm_a=perm_a, perm_b=perm_b)


@dataclass(frozen=True)
class LocalConfig:
    # E template
    template_sample_frac: float = 0.02
    template_min_count: int = 200
    template_max: int = 5000
    line_min_len: int = 20
    line_max_len: int = 240
    # A/B/C LSH
    short_len: int = 200
    short_key_dedup: bool = True
    short_edit_threshold: float = 0.8
    short_pairwise_max: int = 50
    num_perm: int = 128
    band_size: int = 4
    min_band_votes: int = 6
    lsh_sig_jaccard_min: float = 0.0
    lsh_sig_top_k: int = 1
    lsh_sig_perm_sketch: int = 0  # 0 means use full signature length
    lsh_exact_jaccard_min: float = 0.0  # 0 disables exact 5-gram Jaccard verification (long texts)
    lsh_exact_jaccard_on_raw: bool = False  # if True, expects `content_raw` column for verification
    lsh_simhash_max_hd: int = 0  # 0 disables SimHash verification
    lsh_simhash_sample_bits: int = 6  # 1/64
    lsh_simhash_max_samples: int = 512
    seed: int = 42
    max_chars: int = 200_000
    jobs: int = 0  # 0 means use all cores; 1 disables parallelism
    # D containment
    containment_min_len: int = 200
    sample_bits: int = 8
    max_shingle_df: int = 200
    min_child_samples: int = 10
    parent_top_k: int = 3
    containment_ratio: float = 0.9
    containment_parent_min_ratio: float = 1.0
    containment_exact_min: float = 0.0  # 0 disables exact containment verification
    containment_exact_on_raw: bool = False  # if True, expects `content_raw` column for verification


def _resolve_jobs(jobs: int) -> int:
    cpu = os.cpu_count() or 1
    if int(jobs) <= 0:
        return cpu
    return max(1, min(int(jobs), cpu))


_G_PREP_DOC_IDS: list[str] | None = None
_G_PREP_CONTENTS: list[Any] | None = None
_G_PREP_TEMPLATE_HASHES: set[int] | None = None
_G_PREP_CFG: LocalConfig | None = None


def _prep_worker_attach(
    doc_ids: list[str],
    contents: list[Any],
    template_hashes: set[int],
    cfg: LocalConfig,
) -> None:
    global _G_PREP_DOC_IDS, _G_PREP_CONTENTS, _G_PREP_TEMPLATE_HASHES, _G_PREP_CFG
    _G_PREP_DOC_IDS = doc_ids
    _G_PREP_CONTENTS = contents
    _G_PREP_TEMPLATE_HASHES = template_hashes
    _G_PREP_CFG = cfg


def _prep_worker_process(sl: tuple[int, int]) -> dict[str, list[Any]]:
    doc_ids = _G_PREP_DOC_IDS
    contents = _G_PREP_CONTENTS
    tmpl = _G_PREP_TEMPLATE_HASHES
    cfg = _G_PREP_CFG
    if doc_ids is None or contents is None or tmpl is None or cfg is None:  # pragma: no cover
        raise RuntimeError("prepare_df worker not initialized")

    out_doc_id: list[str] = []
    out_raw: list[str] = []
    out_clean: list[str] = []
    out_len: list[int] = []
    out_hash: list[int] = []
    out_short_key: list[str | None] = []

    start, end = sl
    short_len = int(cfg.short_len)
    need_raw = bool(cfg.lsh_exact_jaccard_on_raw) or bool(cfg.containment_exact_on_raw)
    for i in range(start, end):
        doc_id = doc_ids[i]
        content = contents[i]
        raw = _normalize_for_signature(content) if need_raw and isinstance(content, str) else ""
        clean = clean_text(content, template_hashes=tmpl, cfg=cfg)
        clen = len(clean)
        chash = xxhash.xxh64_intdigest(clean.encode("utf-8")) if clean else 0
        sk = _short_dedup_key(clean) if 0 < clen < short_len else None

        out_doc_id.append(doc_id)
        out_raw.append(raw)
        out_clean.append(clean)
        out_len.append(int(clen))
        out_hash.append(int(chash))
        out_short_key.append(sk)

    return {
        "doc_id": out_doc_id,
        "content_raw": out_raw,
        "content_clean": out_clean,
        "content_len": out_len,
        "content_hash": out_hash,
        "short_key": out_short_key,
    }


def discover_template_hashes(df: pd.DataFrame, *, content_col: str, cfg: LocalConfig) -> set[int]:
    rng = random.Random(cfg.seed)
    n = len(df)
    take = max(1, int(n * cfg.template_sample_frac))
    picked = rng.sample(range(n), k=min(take, n))

    ctr: dict[int, int] = {}
    for i in picked:
        content = df.at[i, content_col]
        if not isinstance(content, str) or not content:
            continue
        content = _normalize_text(content)
        emitted = 0
        for raw in content.split("\n"):
            s = _normalize_for_lines(raw)
            if cfg.line_min_len <= len(s) <= cfg.line_max_len:
                h = xxhash.xxh64_intdigest(s.encode("utf-8"))
                ctr[h] = ctr.get(h, 0) + 1
                emitted += 1
                if emitted >= 80:
                    break

    cand = [(h, c) for h, c in ctr.items() if c >= cfg.template_min_count]
    cand.sort(key=lambda x: x[1], reverse=True)
    return {h for h, _ in cand[: cfg.template_max]}


def clean_text(content: Any, *, template_hashes: set[int], cfg: LocalConfig) -> str:
    if not isinstance(content, str) or not content:
        return ""
    content = _normalize_text(content)
    kept: list[str] = []
    for raw in content.split("\n"):
        s = _normalize_for_lines(raw)
        if not s:
            continue
        if cfg.line_min_len <= len(s) <= cfg.line_max_len:
            h = xxhash.xxh64_intdigest(s.encode("utf-8"))
            if h in template_hashes:
                continue
        kept.append(s)
    return "\n".join(kept).strip()


def prepare_df(df_in: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    df0 = df_in[["doc_id", "content"]].copy()
    tmpl = discover_template_hashes(df0, content_col="content", cfg=cfg)

    doc_ids = df0["doc_id"].astype(str).tolist()
    contents = df0["content"].tolist()

    jobs = _resolve_jobs(int(cfg.jobs))
    need_raw = bool(cfg.lsh_exact_jaccard_on_raw) or bool(cfg.containment_exact_on_raw)
    # Avoid process overhead for small-ish frames.
    if jobs == 1 or len(df0) < 5000:
        prepped = {
            "doc_id": [],
            "content_raw": [],
            "content_clean": [],
            "content_len": [],
            "content_hash": [],
            "short_key": [],
        }
        short_len = int(cfg.short_len)
        for doc_id, content in zip(doc_ids, contents, strict=True):
            raw = _normalize_for_signature(content) if need_raw and isinstance(content, str) else ""
            clean = clean_text(content, template_hashes=tmpl, cfg=cfg)
            clen = len(clean)
            chash = xxhash.xxh64_intdigest(clean.encode("utf-8")) if clean else 0
            sk = _short_dedup_key(clean) if 0 < clen < short_len else None

            prepped["doc_id"].append(doc_id)
            prepped["content_raw"].append(raw)
            prepped["content_clean"].append(clean)
            prepped["content_len"].append(int(clen))
            prepped["content_hash"].append(int(chash))
            prepped["short_key"].append(sk)
    else:
        import multiprocessing as mp

        chunk = max(256, len(df0) // (jobs * 4))
        slices = [(i, min(len(df0), i + chunk)) for i in range(0, len(df0), chunk)]

        ctx = mp.get_context("fork")
        with ctx.Pool(
            processes=jobs,
            initializer=_prep_worker_attach,
            initargs=(doc_ids, contents, tmpl, cfg),
        ) as pool:
            parts = pool.map(_prep_worker_process, slices, chunksize=1)

        prepped = {k: [] for k in parts[0].keys()}
        for part in parts:
            for k, v in part.items():
                prepped[k].extend(v)

    df0 = pd.DataFrame(prepped)
    df0["content_len"] = df0["content_len"].astype(int)
    df0["content_hash"] = df0["content_hash"].astype("uint64")

    # Spec requires doc_id to be unique in the output. The raw data is expected to
    # be unique, but we occasionally observe duplicate doc_ids; keep the longest.
    if bool(df0["doc_id"].duplicated().any()):
        df0 = (
            df0.sort_values(["doc_id", "content_len"], ascending=[True, False], kind="mergesort")
            .drop_duplicates(subset=["doc_id"], keep="first")
            .reset_index(drop=True)
        )

    non_empty = df0[df0["content_len"] > 0].drop_duplicates(subset=["content_hash"], keep="first")
    empty = df0[df0["content_len"] == 0]
    return pd.concat([non_empty, empty], ignore_index=True)[
        ["doc_id", "content_raw", "content_clean", "content_len", "content_hash", "short_key"]
    ]


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        p = self.parent
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union_min(self, a: int, b: int) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra


def _bucket_min_rep_matrix(keys: np.ndarray, *, valid: np.ndarray) -> np.ndarray:
    """Compute per-(doc,band) representative = min doc id for that band key.

    Returns an int32 matrix of shape keys.shape, filled with -1 for invalid docs.
    """

    if keys.ndim != 2:
        raise ValueError("keys must be 2D")
    n_docs, num_bands = keys.shape
    if n_docs == 0:
        return np.empty((0, num_bands), dtype=np.int32)

    rep_flat = np.full(n_docs * num_bands, -1, dtype=np.int32)
    if valid.size != n_docs:
        raise ValueError("valid must have length n_docs")

    doc_idx = np.repeat(np.arange(n_docs, dtype=np.int32), num_bands)
    key_flat = keys.reshape(-1)
    valid_flat = np.repeat(valid.astype(np.bool_, copy=False), num_bands)
    if not bool(valid_flat.any()):
        return rep_flat.reshape((n_docs, num_bands))

    keyv = key_flat[valid_flat]
    docv = doc_idx[valid_flat]
    order = np.argsort(keyv, kind="mergesort")
    key_sorted = keyv[order]
    doc_sorted = docv[order]
    if key_sorted.size == 0:
        return rep_flat.reshape((n_docs, num_bands))

    change = np.empty(key_sorted.shape[0], dtype=np.bool_)
    change[0] = True
    change[1:] = key_sorted[1:] != key_sorted[:-1]
    starts = np.nonzero(change)[0]
    reps = np.minimum.reduceat(doc_sorted, starts).astype(np.int32, copy=False)

    ends = np.append(starts[1:], key_sorted.shape[0])
    sizes = (ends - starts).astype(np.int64, copy=False)
    rep_sorted_entries = np.repeat(reps, sizes)

    rep_for_masked = np.empty_like(docv, dtype=np.int32)
    rep_for_masked[order] = rep_sorted_entries
    rep_flat[valid_flat] = rep_for_masked
    return rep_flat.reshape((n_docs, num_bands))


if _nb is not None:

    @_nb.njit(parallel=True, cache=True)
    def _lsh_choose_reps_numba(
        rep_mat: np.ndarray,
        sigs: np.ndarray,
        valid: np.ndarray,
        *,
        need_votes: int,
        top_k: int,
        min_sig_sim: float,
        sketch_len: int,
    ) -> np.ndarray:
        n_docs, num_bands = rep_mat.shape
        out = np.full(n_docs, -1, dtype=np.int32)

        for i in _nb.prange(n_docs):
            if not valid[i]:
                continue

            reps = np.empty(num_bands, dtype=np.int32)
            votes = np.empty(num_bands, dtype=np.int16)
            m = 0
            for b in range(num_bands):
                rep = rep_mat[i, b]
                if rep < 0 or rep == i:
                    continue
                found = False
                for j in range(m):
                    if reps[j] == rep:
                        votes[j] += 1
                        found = True
                        break
                if not found:
                    reps[m] = rep
                    votes[m] = 1
                    m += 1

            if m == 0:
                continue

            consider = top_k if top_k < m else m
            for _ in range(consider):
                best_j = -1
                best_v = -1
                best_rep = 0
                for j in range(m):
                    v = votes[j]
                    if v < 0:
                        continue
                    r = reps[j]
                    if v > best_v or (v == best_v and r < best_rep):
                        best_v = v
                        best_rep = r
                        best_j = j

                if best_j == -1:
                    break

                votes[best_j] = -1
                if best_v < need_votes:
                    break

                rep = best_rep
                if min_sig_sim > 0.0:
                    eq = 0
                    for p in range(sketch_len):
                        if sigs[i, p] == sigs[rep, p]:
                            eq += 1
                    sim = eq / sketch_len
                    if sim < min_sig_sim:
                        continue

                out[i] = rep
                break

        return out


    @_nb.njit(parallel=True, cache=True)
    def _cont_fill_pairs_numba(
        group_starts: np.ndarray,
        group_sizes: np.ndarray,
        group_k: np.ndarray,
        offsets: np.ndarray,
        doc_idx_sorted: np.ndarray,
        lens: np.ndarray,
        out_child: np.ndarray,
        out_parent: np.ndarray,
    ) -> None:
        n_groups = group_starts.shape[0]
        for g in _nb.prange(n_groups):
            start = int(group_starts[g])
            size = int(group_sizes[g])
            k = int(group_k[g])
            out0 = int(offsets[g])

            docs = doc_idx_sorted[start : start + size]

            p_ids = np.empty(k, dtype=np.int32)
            p_lens = np.empty(k, dtype=np.int64)
            p_count = 0

            # Select top-k parents by (len desc, doc_id asc).
            for di in docs:
                did = int(di)
                dl = int(lens[did])
                if p_count < k:
                    p_ids[p_count] = did
                    p_lens[p_count] = dl
                    p_count += 1
                else:
                    worst_id = int(p_ids[k - 1])
                    worst_len = int(p_lens[k - 1])
                    if dl < worst_len or (dl == worst_len and did >= worst_id):
                        continue
                    p_ids[k - 1] = did
                    p_lens[k - 1] = dl

                # Bubble-up insertion sort step.
                j = p_count - 1
                if j >= k:
                    j = k - 1
                while j > 0:
                    a_id = int(p_ids[j])
                    a_len = int(p_lens[j])
                    b_id = int(p_ids[j - 1])
                    b_len = int(p_lens[j - 1])
                    if a_len > b_len or (a_len == b_len and a_id < b_id):
                        p_ids[j] = b_id
                        p_lens[j] = b_len
                        p_ids[j - 1] = a_id
                        p_lens[j - 1] = a_len
                        j -= 1
                    else:
                        break

            # Emit fixed-size (size*k) child-parent pairs (fill -1 for invalid).
            idx = out0
            for di in docs:
                child = int(di)
                child_len = int(lens[child])
                for pj in range(k):
                    parent = int(p_ids[pj])
                    parent_len = int(p_lens[pj])
                    if parent == child:
                        out_child[idx] = -1
                        out_parent[idx] = -1
                        idx += 1
                        continue
                    if parent_len <= child_len:
                        # Parents are sorted by length desc, so remaining are also too short.
                        for _k in range(pj, k):
                            out_child[idx] = -1
                            out_parent[idx] = -1
                            idx += 1
                        break
                    out_child[idx] = child
                    out_parent[idx] = parent
                    idx += 1

_G_LSH_CONTENTS: list[str] | None = None
_G_LSH_LENS: np.ndarray | None = None
_G_LSH_CFG: LocalConfig | None = None
_G_LSH_PERM_A: np.ndarray | None = None
_G_LSH_PERM_B: np.ndarray | None = None
_G_LSH_POWS3: np.ndarray | None = None
_G_LSH_POWS5: np.ndarray | None = None
_G_LSH_NUM_BANDS: int = 0
_G_LSH_C1 = np.uint64(0x9E3779B185EBCA87)
_G_LSH_C2 = np.uint64(0xC2B2AE3D27D4EB4F)

_G_LSH_SHM_VALID = None
_G_LSH_SHM_KEYS = None
_G_LSH_SHM_SIGS = None
_G_LSH_SHM_SIMHASH = None
_G_LSH_VALID: np.ndarray | None = None
_G_LSH_KEYS: np.ndarray | None = None
_G_LSH_SIGS: np.ndarray | None = None
_G_LSH_SIMHASHES: np.ndarray | None = None

_G_LSH_EX_SHM_VALID = None
_G_LSH_EX_SHM_SIGS = None
_G_LSH_EX_SHM_SIMHASH = None
_G_LSH_EX_SHM_REP = None
_G_LSH_EX_SHM_CHOSEN = None
_G_LSH_EX_VALID: np.ndarray | None = None
_G_LSH_EX_SIGS: np.ndarray | None = None
_G_LSH_EX_SIMHASHES: np.ndarray | None = None
_G_LSH_EX_REP_MAT: np.ndarray | None = None
_G_LSH_EX_CHOSEN: np.ndarray | None = None
_G_LSH_EX_VERIFY_CONTENTS: list[str] | None = None
_G_LSH_EX_POWS5: np.ndarray | None = None
_G_LSH_EX_CFG: LocalConfig | None = None
_G_LSH_EX_NEED_VOTES: int = 0
_G_LSH_EX_TOP_K: int = 0
_G_LSH_EX_MIN_SIG_SIM: float = 0.0
_G_LSH_EX_SKETCH_LEN: int = 0
_G_LSH_EX_MIN_EXACT_JACCARD: float = 0.0
_G_LSH_EX_SIMHASH_MAX_HD: int = 0


def _lsh_worker_attach(
    shm_valid_name: str,
    shm_keys_name: str,
    shm_sigs_name: str,
    shm_simhash_name: str | None,
    n_docs: int,
    num_bands: int,
    num_perm: int,
    use_simhash: bool,
) -> None:
    from multiprocessing.shared_memory import SharedMemory

    global _G_LSH_SHM_VALID, _G_LSH_SHM_KEYS, _G_LSH_SHM_SIGS, _G_LSH_SHM_SIMHASH
    global _G_LSH_VALID, _G_LSH_KEYS, _G_LSH_SIGS, _G_LSH_SIMHASHES

    _G_LSH_SHM_VALID = SharedMemory(name=shm_valid_name)
    _G_LSH_SHM_KEYS = SharedMemory(name=shm_keys_name)
    _G_LSH_SHM_SIGS = SharedMemory(name=shm_sigs_name)
    _G_LSH_VALID = np.ndarray((n_docs,), dtype=np.bool_, buffer=_G_LSH_SHM_VALID.buf)
    _G_LSH_KEYS = np.ndarray((n_docs, num_bands), dtype=np.uint64, buffer=_G_LSH_SHM_KEYS.buf)
    _G_LSH_SIGS = np.ndarray((n_docs, num_perm), dtype=np.uint64, buffer=_G_LSH_SHM_SIGS.buf)

    _G_LSH_SIMHASHES = None
    if use_simhash and shm_simhash_name is not None:
        _G_LSH_SHM_SIMHASH = SharedMemory(name=shm_simhash_name)
        _G_LSH_SIMHASHES = np.ndarray((n_docs,), dtype=np.uint64, buffer=_G_LSH_SHM_SIMHASH.buf)
    else:
        _G_LSH_SHM_SIMHASH = None


def _lsh_worker_process(sl: tuple[int, int]) -> None:
    import xxhash

    start, end = sl
    contents = _G_LSH_CONTENTS
    lens = _G_LSH_LENS
    cfg = _G_LSH_CFG
    perm_a = _G_LSH_PERM_A
    perm_b = _G_LSH_PERM_B
    pows3 = _G_LSH_POWS3
    pows5 = _G_LSH_POWS5
    keys = _G_LSH_KEYS
    valid = _G_LSH_VALID
    sigs = _G_LSH_SIGS
    simhashes = _G_LSH_SIMHASHES

    if (
        contents is None
        or lens is None
        or cfg is None
        or perm_a is None
        or perm_b is None
        or pows3 is None
        or pows5 is None
        or keys is None
        or valid is None
        or sigs is None
    ):  # pragma: no cover
        raise RuntimeError("LSH worker not initialized")

    max_u64 = np.uint64(0xFFFFFFFFFFFFFFFF)
    band_size = int(cfg.band_size)
    num_bands = int(_G_LSH_NUM_BANDS)

    for i in range(start, end):
        text = contents[i]
        if not text:
            valid[i] = False
            continue

        if int(lens[i]) < int(cfg.short_len):
            text_type = np.uint64(0)
            hashes = _char_ngram_hashes(text, n=3, pows=pows3, max_chars=cfg.max_chars)
        else:
            text_type = np.uint64(1)
            hashes = _char_ngram_hashes(text, n=5, pows=pows5, max_chars=cfg.max_chars)

        if hashes.size == 0:
            valid[i] = False
            continue

        mixed = _mix64(hashes.astype(np.uint64, copy=False))

        if simhashes is not None and int(cfg.lsh_simhash_max_hd) > 0:
            simhashes[i] = _simhash64_from_mixed(
                mixed,
                sample_bits=int(cfg.lsh_simhash_sample_bits),
                max_samples=int(cfg.lsh_simhash_max_samples),
            )

        sig = _minhash_signature_mixed(mixed, perm_a=perm_a, perm_b=perm_b)
        if sig is None:
            valid[i] = False
            continue

        sigs[i, :] = sig

        sig_bytes = sig.byteswap().tobytes()
        with np.errstate(over="ignore"):
            for b in range(num_bands):
                start_b = b * band_size * 8
                end_b = (b + 1) * band_size * 8
                bh = xxhash.xxh64_intdigest(sig_bytes[start_b:end_b])
                keys[i, b] = np.uint64(bh) ^ (np.uint64(b) * _G_LSH_C1) ^ (text_type * _G_LSH_C2)

    # Ensure unused rows are consistent (mainly for defensive correctness).
    for i in range(start, end):
        if not bool(valid[i]):
            sigs[i, :] = max_u64


def _lsh_exact_worker_attach(
    shm_valid_name: str,
    shm_sigs_name: str,
    shm_simhash_name: str | None,
    shm_rep_name: str,
    shm_chosen_name: str,
    n_docs: int,
    num_bands: int,
    num_perm: int,
    use_simhash: bool,
) -> None:
    from multiprocessing.shared_memory import SharedMemory

    global _G_LSH_EX_SHM_VALID, _G_LSH_EX_SHM_SIGS, _G_LSH_EX_SHM_SIMHASH, _G_LSH_EX_SHM_REP, _G_LSH_EX_SHM_CHOSEN
    global _G_LSH_EX_VALID, _G_LSH_EX_SIGS, _G_LSH_EX_SIMHASHES, _G_LSH_EX_REP_MAT, _G_LSH_EX_CHOSEN

    _G_LSH_EX_SHM_VALID = SharedMemory(name=shm_valid_name)
    _G_LSH_EX_SHM_SIGS = SharedMemory(name=shm_sigs_name)
    _G_LSH_EX_SHM_REP = SharedMemory(name=shm_rep_name)
    _G_LSH_EX_SHM_CHOSEN = SharedMemory(name=shm_chosen_name)

    _G_LSH_EX_VALID = np.ndarray((n_docs,), dtype=np.bool_, buffer=_G_LSH_EX_SHM_VALID.buf)
    _G_LSH_EX_SIGS = np.ndarray((n_docs, num_perm), dtype=np.uint64, buffer=_G_LSH_EX_SHM_SIGS.buf)
    _G_LSH_EX_REP_MAT = np.ndarray((n_docs, num_bands), dtype=np.int32, buffer=_G_LSH_EX_SHM_REP.buf)
    _G_LSH_EX_CHOSEN = np.ndarray((n_docs,), dtype=np.int32, buffer=_G_LSH_EX_SHM_CHOSEN.buf)

    _G_LSH_EX_SIMHASHES = None
    if use_simhash and shm_simhash_name is not None:
        _G_LSH_EX_SHM_SIMHASH = SharedMemory(name=shm_simhash_name)
        _G_LSH_EX_SIMHASHES = np.ndarray((n_docs,), dtype=np.uint64, buffer=_G_LSH_EX_SHM_SIMHASH.buf)
    else:
        _G_LSH_EX_SHM_SIMHASH = None


def _lsh_exact_worker_process(sl: tuple[int, int]) -> None:
    start, end = sl

    valid = _G_LSH_EX_VALID
    sigs = _G_LSH_EX_SIGS
    rep_mat = _G_LSH_EX_REP_MAT
    chosen = _G_LSH_EX_CHOSEN
    simhashes = _G_LSH_EX_SIMHASHES
    verify_contents = _G_LSH_EX_VERIFY_CONTENTS
    pows5 = _G_LSH_EX_POWS5
    cfg = _G_LSH_EX_CFG

    if (
        valid is None
        or sigs is None
        or rep_mat is None
        or chosen is None
        or verify_contents is None
        or pows5 is None
        or cfg is None
    ):  # pragma: no cover
        raise RuntimeError("LSH exact worker not initialized")

    need_votes = int(_G_LSH_EX_NEED_VOTES)
    top_k = int(_G_LSH_EX_TOP_K)
    min_sig_sim = float(_G_LSH_EX_MIN_SIG_SIM)
    sketch_len = int(_G_LSH_EX_SKETCH_LEN)
    min_exact = float(_G_LSH_EX_MIN_EXACT_JACCARD)
    simhash_max_hd = int(_G_LSH_EX_SIMHASH_MAX_HD)

    num_bands = int(rep_mat.shape[1])

    for i in range(start, end):
        if not bool(valid[i]):
            continue

        reps: list[int] = []
        votes: list[int] = []
        for b in range(num_bands):
            rep = int(rep_mat[i, b])
            if rep < 0 or rep == i:
                continue
            try:
                pos = reps.index(rep)
            except ValueError:
                reps.append(rep)
                votes.append(1)
            else:
                votes[pos] += 1

        if not reps:
            continue

        cand = sorted(zip(votes, reps, strict=True), key=lambda x: (-x[0], x[1]))
        # Iterate candidates by vote count; keep behavior aligned with the sequential implementation.
        considered = 0
        for v, rep in cand:
            if v < need_votes:
                break
            considered += 1
            if considered > top_k:
                break

            if min_sig_sim > 0.0:
                if sketch_len <= 0 or sketch_len >= sigs.shape[1]:
                    k = int(sigs.shape[1])
                else:
                    k = int(sketch_len)
                eq = int(np.count_nonzero(sigs[i, :k] == sigs[rep, :k]))
                if (eq / k) < min_sig_sim:
                    continue

            if simhash_max_hd > 0 and simhashes is not None:
                if _hamming_u64(simhashes[i], simhashes[rep]) > simhash_max_hd:
                    continue

            if min_exact > 0.0:
                a_hashes = _char_ngram_hashes(
                    verify_contents[i], n=5, pows=pows5, max_chars=cfg.max_chars
                )
                b_hashes = _char_ngram_hashes(
                    verify_contents[rep], n=5, pows=pows5, max_chars=cfg.max_chars
                )
                sim_exact = _jaccard_from_mixed_sets(_mix64(a_hashes), _mix64(b_hashes))
                if sim_exact < min_exact:
                    continue

            chosen[i] = int(rep)
            break


def _jaccard_from_mixed_sets(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 and b.size == 0:
        return 1.0
    if a.size == 0 or b.size == 0:
        return 0.0
    ua = np.unique(a)
    ub = np.unique(b)
    if ua.size == 0 and ub.size == 0:
        return 1.0
    if ua.size == 0 or ub.size == 0:
        return 0.0
    inter = np.intersect1d(ua, ub, assume_unique=True).size
    union = ua.size + ub.size - inter
    return float(inter / union) if union > 0 else 0.0


def _containment_from_mixed_sets(child: np.ndarray, parent: np.ndarray) -> float:
    if child.size == 0:
        return 1.0
    if parent.size == 0:
        return 0.0
    u_child = np.unique(child)
    if u_child.size == 0:
        return 1.0
    u_parent = np.unique(parent)
    if u_parent.size == 0:
        return 0.0
    inter = np.intersect1d(u_child, u_parent, assume_unique=True).size
    return float(inter / u_child.size)


_G_CONT_CONTENTS: list[str] | None = None
_G_CONT_LENS: np.ndarray | None = None
_G_CONT_CFG: LocalConfig | None = None
_G_CONT_POWS5: np.ndarray | None = None
_G_CONT_MASK: np.uint64 | None = None
_G_CONT_SAMPLE_BITS: int = 0
_G_CONT_MIN_LEN: int = 0


def _cont_worker_process(sl: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    contents = _G_CONT_CONTENTS
    lens = _G_CONT_LENS
    cfg = _G_CONT_CFG
    pows5 = _G_CONT_POWS5
    mask = _G_CONT_MASK
    sample_bits = int(_G_CONT_SAMPLE_BITS)
    min_len = int(_G_CONT_MIN_LEN)
    if (
        contents is None
        or lens is None
        or cfg is None
        or pows5 is None
        or mask is None
    ):  # pragma: no cover
        raise RuntimeError("containment worker not initialized")

    start, end = sl
    sh_parts: list[np.ndarray] = []
    doc_parts: list[np.ndarray] = []
    for i in range(start, end):
        text = contents[i]
        if not text:
            continue
        if int(lens[i]) < min_len:
            continue
        hashes = _char_ngram_hashes(text, n=5, pows=pows5, max_chars=cfg.max_chars)
        if hashes.size == 0:
            continue
        mixed = _mix64(hashes)
        if sample_bits > 0:
            sampled = mixed[(mixed & mask) == np.uint64(0)]
        else:
            sampled = mixed
        if sampled.size == 0:
            continue
        sampled = np.unique(sampled.astype(np.uint64, copy=False))
        sh_parts.append(sampled)
        doc_parts.append(np.full(sampled.shape[0], i, dtype=np.int32))

    if not sh_parts:
        return (np.empty(0, dtype=np.uint64), np.empty(0, dtype=np.int32))
    return (np.concatenate(sh_parts), np.concatenate(doc_parts))


_G_CONT_EX_PAIRS: list[tuple[int, int]] | None = None
_G_CONT_EX_VERIFY_CONTENTS: list[str] | None = None
_G_CONT_EX_POWS5: np.ndarray | None = None
_G_CONT_EX_CFG: LocalConfig | None = None
_G_CONT_EX_MIN_EXACT: float = 0.0


def _cont_exact_worker_process(sl: tuple[int, int]) -> list[int]:
    pairs = _G_CONT_EX_PAIRS
    verify_contents = _G_CONT_EX_VERIFY_CONTENTS
    pows5 = _G_CONT_EX_POWS5
    cfg = _G_CONT_EX_CFG
    min_exact = float(_G_CONT_EX_MIN_EXACT)
    if pairs is None or verify_contents is None or pows5 is None or cfg is None:  # pragma: no cover
        raise RuntimeError("containment exact worker not initialized")

    start, end = sl
    out: list[int] = []
    for j in range(start, end):
        child, parent = pairs[j]
        child_hashes = _char_ngram_hashes(
            verify_contents[child], n=5, pows=pows5, max_chars=cfg.max_chars
        )
        parent_hashes = _char_ngram_hashes(
            verify_contents[parent], n=5, pows=pows5, max_chars=cfg.max_chars
        )
        sim_exact = _containment_from_mixed_sets(_mix64(child_hashes), _mix64(parent_hashes))
        if sim_exact >= min_exact:
            out.append(child)
    return out


def lsh_dedup_prepared(df: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    global _G_LSH_CONTENTS, _G_LSH_LENS, _G_LSH_CFG, _G_LSH_PERM_A, _G_LSH_PERM_B, _G_LSH_POWS3, _G_LSH_POWS5, _G_LSH_NUM_BANDS

    if cfg.num_perm % cfg.band_size != 0:
        raise ValueError("num_perm must be divisible by band_size")

    max_u64 = np.uint64(0xFFFFFFFFFFFFFFFF)
    perm_a, perm_b = _make_permutations(cfg.num_perm, cfg.seed)
    pows3 = _poly_pows(3)
    pows5 = _poly_pows(5)
    num_bands = cfg.num_perm // cfg.band_size

    contents = df["content_clean"].astype(str).tolist()
    if float(cfg.lsh_exact_jaccard_min) > 0.0 and bool(cfg.lsh_exact_jaccard_on_raw):
        if "content_raw" not in df.columns:
            raise KeyError("lsh_exact_jaccard_on_raw=True requires `content_raw` column in df")
        verify_contents = df["content_raw"].astype(str).tolist()
    else:
        verify_contents = contents
    lens = df["content_len"].astype(int).to_numpy()
    use_simhash = int(cfg.lsh_simhash_max_hd) > 0

    jobs = int(cfg.jobs)
    if jobs <= 0:
        jobs = os.cpu_count() or 1
    jobs = max(1, min(jobs, os.cpu_count() or 1))

    shm_valid = shm_keys = shm_sigs = shm_simhash = None
    shm_rep = shm_chosen = None

    try:
        # Compute band keys (+ optional signatures / simhash) either sequentially or in parallel.
        if jobs == 1 or len(df) < 2000:
            keys = np.zeros((len(df), num_bands), dtype=np.uint64)
            valid = np.ones(len(df), dtype=bool)
            sigs = np.full((len(df), cfg.num_perm), max_u64, dtype=np.uint64)
            simhashes = np.zeros(len(df), dtype=np.uint64) if use_simhash else None

            for i, text in enumerate(contents):
                if not text:
                    valid[i] = False
                    continue
                if lens[i] < cfg.short_len:
                    text_type = np.uint64(0)
                    hashes = _char_ngram_hashes(text, n=3, pows=pows3, max_chars=cfg.max_chars)
                else:
                    text_type = np.uint64(1)
                    hashes = _char_ngram_hashes(text, n=5, pows=pows5, max_chars=cfg.max_chars)
                mixed = _mix64(hashes.astype(np.uint64, copy=False)) if hashes.size else hashes
                if use_simhash and simhashes is not None:
                    simhashes[i] = _simhash64_from_mixed(
                        mixed,
                        sample_bits=int(cfg.lsh_simhash_sample_bits),
                        max_samples=int(cfg.lsh_simhash_max_samples),
                    )
                sig = _minhash_signature_mixed(mixed, perm_a=perm_a, perm_b=perm_b)
                if sig is None:
                    valid[i] = False
                    continue
                sigs[i, :] = sig
                sig_bytes = sig.byteswap().tobytes()
                with np.errstate(over="ignore"):
                    for b in range(num_bands):
                        start = b * cfg.band_size * 8
                        end = (b + 1) * cfg.band_size * 8
                        bh = xxhash.xxh64_intdigest(sig_bytes[start:end])
                        keys[i, b] = np.uint64(bh) ^ (np.uint64(b) * _G_LSH_C1) ^ (text_type * _G_LSH_C2)
        else:
            # Parallel per-doc signature computation (shared memory arrays, fork-based).
            from multiprocessing.shared_memory import SharedMemory
            import multiprocessing as mp

            n_docs = len(df)
            shm_valid = SharedMemory(create=True, size=np.dtype(np.bool_).itemsize * n_docs)
            shm_keys = SharedMemory(create=True, size=np.dtype(np.uint64).itemsize * n_docs * num_bands)
            shm_sigs = SharedMemory(create=True, size=np.dtype(np.uint64).itemsize * n_docs * int(cfg.num_perm))
            shm_simhash = (
                SharedMemory(create=True, size=np.dtype(np.uint64).itemsize * n_docs) if use_simhash else None
            )

            valid = np.ndarray((n_docs,), dtype=np.bool_, buffer=shm_valid.buf)
            keys = np.ndarray((n_docs, num_bands), dtype=np.uint64, buffer=shm_keys.buf)
            sigs = np.ndarray((n_docs, int(cfg.num_perm)), dtype=np.uint64, buffer=shm_sigs.buf)
            simhashes = (
                np.ndarray((n_docs,), dtype=np.uint64, buffer=shm_simhash.buf) if shm_simhash is not None else None
            )

            valid.fill(True)
            keys.fill(np.uint64(0))
            sigs.fill(max_u64)
            if simhashes is not None:
                simhashes.fill(np.uint64(0))

            _G_LSH_CONTENTS = contents
            _G_LSH_LENS = lens
            _G_LSH_CFG = cfg
            _G_LSH_PERM_A = perm_a
            _G_LSH_PERM_B = perm_b
            _G_LSH_POWS3 = pows3
            _G_LSH_POWS5 = pows5
            _G_LSH_NUM_BANDS = num_bands

            # Partition in coarse slices to amortize process overhead.
            chunk = max(256, n_docs // (jobs * 4))
            slices = [(i, min(n_docs, i + chunk)) for i in range(0, n_docs, chunk)]

            ctx = mp.get_context("fork")
            with ctx.Pool(
                processes=jobs,
                initializer=_lsh_worker_attach,
                initargs=(
                    shm_valid.name,
                    shm_keys.name,
                    shm_sigs.name,
                    shm_simhash.name if shm_simhash is not None else None,
                    n_docs,
                    num_bands,
                    int(cfg.num_perm),
                    bool(use_simhash),
                ),
            ) as pool:
                for _ in pool.imap_unordered(_lsh_worker_process, slices, chunksize=1):
                    pass

        uf = UnionFind(len(df))
        need_votes = max(1, min(int(cfg.min_band_votes), num_bands))
        top_k = max(1, int(cfg.lsh_sig_top_k))
        min_sig_sim = float(cfg.lsh_sig_jaccard_min)
        min_exact_jaccard = float(cfg.lsh_exact_jaccard_min)
        sketch_len = int(cfg.lsh_sig_perm_sketch)
        if sketch_len <= 0 or sketch_len >= sigs.shape[1]:
            sketch_len = int(sigs.shape[1])

        # Fast path: parallel per-doc "band vote" selection in Numba threads.
        # Only enabled when we don't need expensive Python-only verifications.
        if _nb is not None and jobs > 1 and min_exact_jaccard <= 0.0 and not use_simhash:
            rep_mat = _bucket_min_rep_matrix(keys, valid=valid)

            prev_threads: int | None = None
            try:
                prev_threads = int(_nb.get_num_threads())
                _nb.set_num_threads(int(jobs))
                chosen = _lsh_choose_reps_numba(
                    rep_mat,
                    sigs,
                    valid,
                    need_votes=int(need_votes),
                    top_k=int(top_k),
                    min_sig_sim=float(min_sig_sim),
                    sketch_len=int(sketch_len),
                )
            finally:
                if prev_threads is not None:
                    _nb.set_num_threads(prev_threads)

            for i in range(len(df)):
                rep = int(chosen[i])
                if rep >= 0:
                    uf.union_min(i, rep)
        elif (
            (min_exact_jaccard > 0.0 or use_simhash)
            and jobs > 1
            and len(df) >= 2000
            and shm_valid is not None
            and shm_sigs is not None
        ):
            # Verified variant: parallelize per-doc candidate scanning + optional exact/simhash checks.
            # Keeps the same candidate ordering semantics as the sequential path, but runs it across
            # slices in a process pool to utilize multi-core machines.
            from multiprocessing.shared_memory import SharedMemory
            import multiprocessing as mp

            rep_mat = _bucket_min_rep_matrix(keys, valid=valid)

            # The verification workers are forked, so we can share large Python objects via
            # copy-on-write globals (avoid pickling huge string lists).
            global _G_LSH_EX_VERIFY_CONTENTS, _G_LSH_EX_POWS5, _G_LSH_EX_CFG
            global _G_LSH_EX_NEED_VOTES, _G_LSH_EX_TOP_K, _G_LSH_EX_MIN_SIG_SIM, _G_LSH_EX_SKETCH_LEN, _G_LSH_EX_MIN_EXACT_JACCARD, _G_LSH_EX_SIMHASH_MAX_HD

            _G_LSH_EX_VERIFY_CONTENTS = verify_contents
            _G_LSH_EX_POWS5 = pows5
            _G_LSH_EX_CFG = cfg
            _G_LSH_EX_NEED_VOTES = int(need_votes)
            _G_LSH_EX_TOP_K = int(top_k)
            _G_LSH_EX_MIN_SIG_SIM = float(min_sig_sim)
            _G_LSH_EX_SKETCH_LEN = int(sketch_len)
            _G_LSH_EX_MIN_EXACT_JACCARD = float(min_exact_jaccard)
            _G_LSH_EX_SIMHASH_MAX_HD = int(cfg.lsh_simhash_max_hd)

            n_docs = len(df)
            shm_rep = SharedMemory(create=True, size=np.dtype(np.int32).itemsize * n_docs * num_bands)
            shm_chosen = SharedMemory(create=True, size=np.dtype(np.int32).itemsize * n_docs)

            rep_sh = np.ndarray((n_docs, num_bands), dtype=np.int32, buffer=shm_rep.buf)
            rep_sh[:, :] = rep_mat

            chosen_sh = np.ndarray((n_docs,), dtype=np.int32, buffer=shm_chosen.buf)
            chosen_sh.fill(np.int32(-1))

            chunk = max(256, n_docs // (jobs * 4))
            slices = [(i, min(n_docs, i + chunk)) for i in range(0, n_docs, chunk)]

            ctx = mp.get_context("fork")
            with ctx.Pool(
                processes=jobs,
                initializer=_lsh_exact_worker_attach,
                initargs=(
                    shm_valid.name,
                    shm_sigs.name,
                    shm_simhash.name if shm_simhash is not None else None,
                    shm_rep.name,
                    shm_chosen.name,
                    n_docs,
                    num_bands,
                    int(cfg.num_perm),
                    bool(use_simhash),
                ),
            ) as pool:
                for _ in pool.imap_unordered(_lsh_exact_worker_process, slices, chunksize=1):
                    pass

            for i in range(len(df)):
                rep = int(chosen_sh[i])
                if rep >= 0:
                    uf.union_min(i, rep)

            _G_LSH_EX_VERIFY_CONTENTS = None
            _G_LSH_EX_POWS5 = None
            _G_LSH_EX_CFG = None
            _G_LSH_EX_NEED_VOTES = 0
            _G_LSH_EX_TOP_K = 0
            _G_LSH_EX_MIN_SIG_SIM = 0.0
            _G_LSH_EX_SKETCH_LEN = 0
            _G_LSH_EX_MIN_EXACT_JACCARD = 0.0
            _G_LSH_EX_SIMHASH_MAX_HD = 0
        else:
            bucket_min: dict[int, int] = {}
            for i in range(len(df)):
                if not valid[i]:
                    continue
                for b in range(num_bands):
                    k = int(keys[i, b])
                    cur = bucket_min.get(k)
                    if cur is None or i < cur:
                        bucket_min[k] = i

            for i in range(len(df)):
                if not valid[i]:
                    continue
                vote: dict[int, int] = {}
                for b in range(num_bands):
                    rep = bucket_min.get(int(keys[i, b]))
                    if rep is None or rep == i:
                        continue
                    vote[rep] = vote.get(rep, 0) + 1
                if not vote:
                    continue
                candidates = sorted(vote.items(), key=lambda x: (-x[1], x[0]))
                if candidates[0][1] < need_votes:
                    continue
                for rep, v in candidates[:top_k]:
                    if v < need_votes:
                        break
                    if min_sig_sim > 0.0:
                        k = int(cfg.lsh_sig_perm_sketch)
                        if 0 < k < sigs.shape[1]:
                            sim = float(np.mean(sigs[i, :k] == sigs[rep, :k]))
                        else:
                            sim = float(np.mean(sigs[i, :] == sigs[rep, :]))
                        if sim < min_sig_sim:
                            continue
                    if min_exact_jaccard > 0.0:
                        a_hashes = _char_ngram_hashes(
                            verify_contents[i], n=5, pows=pows5, max_chars=cfg.max_chars
                        )
                        b_hashes = _char_ngram_hashes(
                            verify_contents[rep], n=5, pows=pows5, max_chars=cfg.max_chars
                        )
                        sim_exact = _jaccard_from_mixed_sets(_mix64(a_hashes), _mix64(b_hashes))
                        if sim_exact < min_exact_jaccard:
                            continue
                    if use_simhash and simhashes is not None:
                        if _hamming_u64(simhashes[i], simhashes[rep]) > int(cfg.lsh_simhash_max_hd):
                            continue
                    uf.union_min(i, rep)
                    break

        roots = [uf.find(i) for i in range(len(df))]
        best: dict[int, int] = {}
        for i, r in enumerate(roots):
            cur = best.get(r)
            if cur is None or lens[i] > lens[cur] or (lens[i] == lens[cur] and i < cur):
                best[r] = i
        keep_idx = sorted(best.values())
        return df.iloc[keep_idx].reset_index(drop=True)
    finally:
        if shm_valid is not None:
            shm_valid.close()
            shm_valid.unlink()
        if shm_keys is not None:
            shm_keys.close()
            shm_keys.unlink()
        if shm_sigs is not None:
            shm_sigs.close()
            shm_sigs.unlink()
        if shm_simhash is not None:
            shm_simhash.close()
            shm_simhash.unlink()
        if shm_rep is not None:
            shm_rep.close()
            shm_rep.unlink()
        if shm_chosen is not None:
            shm_chosen.close()
            shm_chosen.unlink()
        # Drop large fork-shared globals to avoid accidental retention.
        _G_LSH_CONTENTS = None
        _G_LSH_LENS = None
        _G_LSH_CFG = None
        _G_LSH_PERM_A = None
        _G_LSH_PERM_B = None
        _G_LSH_POWS3 = None
        _G_LSH_POWS5 = None


def remove_contained_children_prepared(df: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    pows5 = _poly_pows(5)

    contents = df["content_clean"].astype(str).tolist()
    if float(cfg.containment_exact_min) > 0.0 and bool(cfg.containment_exact_on_raw):
        if "content_raw" not in df.columns:
            raise KeyError("containment_exact_on_raw=True requires `content_raw` column in df")
        verify_contents = df["content_raw"].astype(str).tolist()
    else:
        verify_contents = contents
    lens = df["content_len"].astype(int).to_numpy()

    sample_bits = int(cfg.sample_bits)
    mask = np.uint64((1 << sample_bits) - 1) if sample_bits > 0 else np.uint64(0)
    min_len = int(cfg.containment_min_len)

    jobs = _resolve_jobs(int(cfg.jobs))
    if jobs == 1 or len(df) < 5000:
        sh_parts: list[np.ndarray] = []
        doc_parts: list[np.ndarray] = []
        for i, text in enumerate(contents):
            if not text:
                continue
            if int(lens[i]) < min_len:
                continue
            hashes = _char_ngram_hashes(text, n=5, pows=pows5, max_chars=cfg.max_chars)
            if hashes.size == 0:
                continue
            mixed = _mix64(hashes)
            if sample_bits > 0:
                sampled = mixed[(mixed & mask) == np.uint64(0)]
            else:
                sampled = mixed
            if sampled.size == 0:
                continue
            sampled = np.unique(sampled.astype(np.uint64, copy=False))
            sh_parts.append(sampled)
            doc_parts.append(np.full(sampled.shape[0], i, dtype=np.int32))
        if not sh_parts:
            return df
        shingles = np.concatenate(sh_parts)
        doc_idx = np.concatenate(doc_parts)
    else:
        # NOTE: This step used to fork a process pool and return large numpy arrays
        # back to the parent. On large shards this can cause extreme peak memory due
        # to per-process allocations + pickling/unpickling copies, leading to OOM
        # kills and stuck evaluation runs. Thread parallelism avoids those copies.
        from concurrent.futures import ThreadPoolExecutor

        global _G_CONT_CONTENTS, _G_CONT_LENS, _G_CONT_CFG, _G_CONT_POWS5, _G_CONT_MASK, _G_CONT_SAMPLE_BITS, _G_CONT_MIN_LEN

        try:
            _G_CONT_CONTENTS = contents
            _G_CONT_LENS = lens
            _G_CONT_CFG = cfg
            _G_CONT_POWS5 = pows5
            _G_CONT_MASK = mask
            _G_CONT_SAMPLE_BITS = sample_bits
            _G_CONT_MIN_LEN = min_len

            chunk = max(128, len(df) // (jobs * 4))
            slices = [(i, min(len(df), i + chunk)) for i in range(0, len(df), chunk)]

            with ThreadPoolExecutor(max_workers=jobs) as ex:
                parts = list(ex.map(_cont_worker_process, slices))
        finally:
            _G_CONT_CONTENTS = None
            _G_CONT_LENS = None
            _G_CONT_CFG = None
            _G_CONT_POWS5 = None
            _G_CONT_MASK = None
            _G_CONT_SAMPLE_BITS = 0
            _G_CONT_MIN_LEN = 0

        sh_arrs = [p[0] for p in parts if p[0].size]
        doc_arrs = [p[1] for p in parts if p[1].size]
        if not sh_arrs:
            return df
        shingles = np.concatenate(sh_arrs)
        doc_idx = np.concatenate(doc_arrs)

    if shingles.size == 0:
        return df

    order = np.argsort(shingles, kind="mergesort")
    shingles = shingles[order]
    doc_idx = doc_idx[order]

    top_k = max(1, int(cfg.parent_top_k))
    max_df = int(cfg.max_shingle_df)
    n_docs = int(len(df))

    # Group boundaries for each shingle value.
    change = np.empty(shingles.shape[0], dtype=np.bool_)
    change[0] = True
    change[1:] = shingles[1:] != shingles[:-1]
    starts = np.nonzero(change)[0]
    ends = np.append(starts[1:], shingles.shape[0])
    sizes = ends - starts

    # Denominator per doc: number of sampled shingles whose DF <= max_df (includes df=1).
    mask_total = np.repeat(sizes <= max_df, sizes)
    doc_total = np.bincount(doc_idx[mask_total], minlength=n_docs).astype(np.int32, copy=False)

    # For informative shingles (2..max_df), vote for top-k longest parent candidates.
    # Fast path uses Numba to emit (child,parent) pairs, then counts overlaps via sort+unique.
    # Fallback uses a Python dict (slower, but handles extreme pair explosion safely).
    best: dict[int, tuple[float, int, int, int]] = {}
    did_count_pairs = False
    if _nb is not None and jobs > 1:
        info_mask = (sizes >= 2) & (sizes <= max_df)
        g_starts = starts[info_mask].astype(np.int64, copy=False)
        g_sizes = sizes[info_mask].astype(np.int32, copy=False)
        if not bool(g_starts.size):
            return df
        g_k = np.minimum(g_sizes, np.int32(int(top_k))).astype(np.int32, copy=False)
        pair_counts = g_sizes.astype(np.int64, copy=False) * g_k.astype(np.int64, copy=False)
        total_pairs = int(pair_counts.sum())
        # Guard: avoid accidental OOM on pathological settings.
        if 0 < total_pairs <= 200_000_000:
            offsets = np.empty(g_starts.shape[0], dtype=np.int64)
            offsets[0] = 0
            if offsets.shape[0] > 1:
                offsets[1:] = np.cumsum(pair_counts[:-1])

            out_child = np.empty(total_pairs, dtype=np.int32)
            out_parent = np.empty(total_pairs, dtype=np.int32)

            prev_threads: int | None = None
            try:
                prev_threads = int(_nb.get_num_threads())
                _nb.set_num_threads(int(jobs))
                _cont_fill_pairs_numba(
                    g_starts,
                    g_sizes,
                    g_k,
                    offsets,
                    doc_idx,
                    lens.astype(np.int64, copy=False),
                    out_child=out_child,
                    out_parent=out_parent,
                )
            finally:
                if prev_threads is not None:
                    _nb.set_num_threads(prev_threads)

            did_count_pairs = True
            mask_pairs = out_child >= 0
            if not bool(mask_pairs.any()):
                return df
            child_arr = out_child[mask_pairs].astype(np.int64, copy=False)
            parent_arr = out_parent[mask_pairs].astype(np.int64, copy=False)
            pair_key = child_arr * n_docs + parent_arr
            uniq, cnts = np.unique(pair_key, return_counts=True)

            for idx in range(uniq.shape[0]):
                key = int(uniq[idx])
                sc = int(cnts[idx])
                child = key // n_docs
                parent = key - child * n_docs

                denom = int(doc_total[child])
                if denom < int(cfg.min_child_samples):
                    continue
                ratio = sc / denom
                if ratio < float(cfg.containment_ratio):
                    continue
                parent_len = int(lens[parent])
                child_len = int(lens[child])
                if parent_len <= child_len:
                    continue
                if float(cfg.containment_parent_min_ratio) > 1.0:
                    min_parent_len = int(math.ceil(child_len * float(cfg.containment_parent_min_ratio)))
                    if parent_len < min_parent_len:
                        continue
                cur = best.get(child)
                cand = (float(ratio), parent_len, -parent, parent)
                if cur is None or cand > cur:
                    best[child] = cand

    if not did_count_pairs:
        shared: dict[tuple[int, int], int] = {}
        for start, end, dfc in zip(starts.tolist(), ends.tolist(), sizes.tolist(), strict=True):
            if dfc < 2 or dfc > max_df:
                continue
            docs = doc_idx[start:end]
            lens_docs = lens[docs].astype(np.int64, copy=False)
            ord2 = np.lexsort((docs.astype(np.int64, copy=False), -lens_docs))
            docs_sorted = docs[ord2]
            parents = docs_sorted[:top_k]
            parent_lens = lens[parents].astype(np.int64, copy=False)

            parents_list = parents.tolist()
            parent_lens_list = parent_lens.tolist()
            for child in docs_sorted.tolist():
                child_len = int(lens[child])
                for parent, p_len in zip(parents_list, parent_lens_list, strict=True):
                    if parent == child:
                        continue
                    if int(p_len) <= child_len:
                        break
                    key = (int(child), int(parent))
                    shared[key] = shared.get(key, 0) + 1

        for (child, parent), sc in shared.items():
            denom = int(doc_total[child])
            if denom < cfg.min_child_samples:
                continue
            ratio = sc / denom
            if ratio < cfg.containment_ratio:
                continue
            parent_len = int(lens[parent])
            child_len = int(lens[child])
            if parent_len <= child_len:
                continue
            if cfg.containment_parent_min_ratio > 1.0:
                min_parent_len = int(math.ceil(child_len * float(cfg.containment_parent_min_ratio)))
                if parent_len < min_parent_len:
                    continue
            cur = best.get(child)
            cand = (ratio, parent_len, -parent, parent)
            if cur is None or cand > cur:
                best[child] = cand

    to_remove = set(best.keys())
    min_exact = float(cfg.containment_exact_min)
    if min_exact > 0.0 and to_remove:
        pairs = [(int(child), int(parent)) for child, (_, __, ___, parent) in best.items()]
        if jobs == 1 or len(pairs) < 2000:
            verified_remove: set[int] = set()
            for child, parent in pairs:
                child_hashes = _char_ngram_hashes(
                    verify_contents[child], n=5, pows=pows5, max_chars=cfg.max_chars
                )
                parent_hashes = _char_ngram_hashes(
                    verify_contents[parent], n=5, pows=pows5, max_chars=cfg.max_chars
                )
                sim_exact = _containment_from_mixed_sets(_mix64(child_hashes), _mix64(parent_hashes))
                if sim_exact >= min_exact:
                    verified_remove.add(child)
            to_remove = verified_remove
        else:
            # Same rationale as the shingle extraction above: threads avoid copying
            # very large inputs between processes.
            from concurrent.futures import ThreadPoolExecutor

            global _G_CONT_EX_PAIRS, _G_CONT_EX_VERIFY_CONTENTS, _G_CONT_EX_POWS5, _G_CONT_EX_CFG, _G_CONT_EX_MIN_EXACT
            try:
                _G_CONT_EX_PAIRS = pairs
                _G_CONT_EX_VERIFY_CONTENTS = verify_contents
                _G_CONT_EX_POWS5 = pows5
                _G_CONT_EX_CFG = cfg
                _G_CONT_EX_MIN_EXACT = float(min_exact)

                chunk = max(256, len(pairs) // (jobs * 4))
                slices = [(i, min(len(pairs), i + chunk)) for i in range(0, len(pairs), chunk)]

                with ThreadPoolExecutor(max_workers=jobs) as ex:
                    parts = list(ex.map(_cont_exact_worker_process, slices))
            finally:
                _G_CONT_EX_PAIRS = None
                _G_CONT_EX_VERIFY_CONTENTS = None
                _G_CONT_EX_POWS5 = None
                _G_CONT_EX_CFG = None
                _G_CONT_EX_MIN_EXACT = 0.0

            verified_remove = set()
            for part in parts:
                verified_remove.update(part)
            to_remove = verified_remove

    if not to_remove:
        return df
    keep_idx = [i for i in range(len(df)) if i not in to_remove]
    return df.iloc[keep_idx].reset_index(drop=True)


def short_key_dedup_prepared(df: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    if not cfg.short_key_dedup:
        return df

    if "short_key" not in df.columns:
        df = df.copy()
        df["short_key"] = None
        short_mask = (df["content_len"] > 0) & (df["content_len"] < cfg.short_len)
        if short_mask.any():
            df.loc[short_mask, "short_key"] = df.loc[short_mask, "content_clean"].map(_short_dedup_key)

    keys = df["short_key"].tolist()
    if not any(isinstance(k, str) and k for k in keys):
        return df

    contents = df["content_clean"].astype(str).tolist()
    lens = df["content_len"].astype(int).to_numpy()

    to_remove = set()
    groups: dict[str, list[int]] = {}
    for i, k in enumerate(keys):
        if isinstance(k, str) and k:
            groups.setdefault(k, []).append(i)

    max_pairwise = max(2, int(cfg.short_pairwise_max))
    for _, idxs in groups.items():
        if len(idxs) <= 1:
            continue

        if len(idxs) <= max_pairwise:
            # Small-group exact clustering by EditSim threshold.
            uf = UnionFind(len(idxs))
            for a_pos in range(len(idxs)):
                ia = idxs[a_pos]
                ta = contents[ia]
                for b_pos in range(a_pos + 1, len(idxs)):
                    ib = idxs[b_pos]
                    tb = contents[ib]
                    max_len = max(len(ta), len(tb))
                    if max_len == 0:
                        continue
                    max_dist = int(math.ceil((1.0 - cfg.short_edit_threshold) * max_len))
                    if abs(len(ta) - len(tb)) > max_dist:
                        continue
                    if _edit_similarity(ta, tb) >= cfg.short_edit_threshold:
                        uf.union_min(a_pos, b_pos)

            roots = [uf.find(i) for i in range(len(idxs))]
            best: dict[int, int] = {}
            for pos, r in enumerate(roots):
                di = idxs[pos]
                cur = best.get(r)
                if cur is None or int(lens[di]) > int(lens[cur]) or (
                    int(lens[di]) == int(lens[cur]) and di < cur
                ):
                    best[r] = di
            keep = set(best.values())
            for di in idxs:
                if di not in keep:
                    to_remove.add(di)
            continue

        # Large groups: keep a representative and verify each row against it.
        rep = idxs[0]
        for di in idxs[1:]:
            if int(lens[di]) > int(lens[rep]) or (
                int(lens[di]) == int(lens[rep]) and di < rep
            ):
                rep = di

        rep_text = contents[rep]
        for di in idxs:
            if di == rep:
                continue
            a = contents[di]
            b = rep_text
            max_len = max(len(a), len(b))
            if max_len == 0:
                continue
            max_dist = int(math.ceil((1.0 - cfg.short_edit_threshold) * max_len))
            if abs(len(a) - len(b)) > max_dist:
                continue
            if _edit_similarity(a, b) >= cfg.short_edit_threshold:
                to_remove.add(di)

    if not to_remove:
        return df
    keep_idx = [i for i in range(len(df)) if i not in to_remove]
    return df.iloc[keep_idx].reset_index(drop=True)


def run_dedup_prepared(df_prepared: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    df0 = short_key_dedup_prepared(df_prepared, cfg=cfg)
    short_mask = df0["content_len"].astype(int) < int(cfg.short_len)
    short_df = df0[short_mask]
    long_df = df0[~short_mask]

    if len(long_df) and len(short_df):
        long_df = lsh_dedup_prepared(long_df.reset_index(drop=True), cfg=cfg)
        df1 = pd.concat([long_df, short_df.reset_index(drop=True)], ignore_index=True)
    elif len(long_df):
        df1 = lsh_dedup_prepared(long_df.reset_index(drop=True), cfg=cfg)
    else:
        df1 = short_df.reset_index(drop=True)

    df2 = remove_contained_children_prepared(df1, cfg=cfg)
    return df2


def run_local_dedup(df_in: pd.DataFrame, *, cfg: LocalConfig) -> pd.DataFrame:
    pre = prepare_df(df_in, cfg=cfg)
    out = run_dedup_prepared(pre, cfg=cfg)
    out = out.drop_duplicates(subset=["doc_id"], keep="first")
    return out[["doc_id", "content_clean"]].rename(columns={"content_clean": "content"}).reset_index(drop=True)

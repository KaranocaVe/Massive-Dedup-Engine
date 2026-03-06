from __future__ import annotations

"""Competition-ready dedup primitives (MaxFrame).

Design goals:
- Language-agnostic: character n-grams (spec uses char 5-gram).
- Scalable: avoid materializing full MinHash signatures as columns.
- Conservative: use LSH "band votes" to reduce false positives (protect F).
- Portable: pure Python + NumPy; external deps via `with_python_requirements`.
"""

import html
import re
import unicodedata
from typing import Callable

import numpy as np
import pandas as pd

try:
    import maxframe.dataframe as md
    from maxframe.udf import with_python_requirements, with_resource_libraries
except ImportError:  # MaxCompute Python UDF runtime may not ship MaxFrame.
    md = None

    def with_python_requirements(*_requirements: str, **_kwargs):
        def _decorator(func):
            return func

        return _decorator

    def with_resource_libraries(*_resources: str, **_kwargs):
        def _decorator(func):
            return func

        return _decorator

_WS_RE = re.compile(r"\s+")
_SHORT_KEY_RE = re.compile(r"[^\w]+", flags=re.UNICODE)
_SHORT_KEY_DIGIT_RE = re.compile(r"\d+")
_TEMPLATE_SPLIT_RE = re.compile(r"[\n\r]+|[。！？!?；;\\.]+")
_TEMPLATE_HASH_DIGIT_RE = re.compile(r"\d+")
_BOILERPLATE_KW_RE = re.compile(
    r"(?:"
    r"copyright|all\s+rights\s+reserved|cookies?|privacy|terms|dmca|"
    r"icp|备案|公网安备|版权所有|免责声明|隐私|条款|关于我们|联系我们|网站地图|"
    r"首页|登录|注册|订阅|会员|app下载|客户端|返回顶部|分享到|阅读原文|点击查看|点击下载"
    r")",
    flags=re.IGNORECASE,
)
_BOILERPLATE_SEP_RE = re.compile(r"(?:\|{2,}|={3,}|-{3,}|_{3,}|>{2,}|»|›)")
_ALPHA_CJK_RE = re.compile(r"[A-Za-z\u4e00-\u9fff]")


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


def _is_boundary_boilerplate(seg: str) -> bool:
    """Heuristic: identify likely boilerplate segments near doc boundaries.

    Motivation: A-type detection points can wrap the same core content with *diverse*
    (sometimes low-frequency) templates. Pure frequency-based template mining may miss
    these. This heuristic is intentionally applied only near boundaries in the cleaner.
    """
    if not seg:
        return True

    s = seg.strip()
    if not s:
        return True

    # Very short fragments are rarely useful as main content when they appear near boundaries.
    if len(s) <= 3:
        return True

    if _BOILERPLATE_KW_RE.search(s) is not None:
        return True

    # Common navigation separators / rulers.
    if _BOILERPLATE_SEP_RE.search(s) is not None:
        return True

    if s.count("|") >= 2 or s.count(">") >= 2:
        return True

    # If the segment is mostly non-letter symbols (e.g., menus, breadcrumbs),
    # treat it as boilerplate. Keep this conservative to avoid dropping short
    # genuine sentences.
    if len(s) <= 160:
        alpha = 0
        for _ in _ALPHA_CJK_RE.finditer(s):
            alpha += 1
        if alpha == 0:
            return True
        if alpha / float(len(s)) < 0.28:
            return True

    return False


def _normalize_for_template_hash(line: str) -> str:
    """Normalize a candidate template line for hashing.

    Goal: treat small dynamic parts (e.g., years / counters) as equivalent so
    frequency counting is more robust, improving A/E recall.
    """
    # NOTE: Callers pass a _normalize_for_lines()-normalized string (trimmed +
    # whitespace-collapsed). Keep this function lightweight as it runs on every
    # extracted segment.
    s = line
    if not s:
        return ""
    s = s.lower()
    s = _TEMPLATE_HASH_DIGIT_RE.sub("0", s)
    return s


def _normalize_for_signature(text: str) -> str:
    text = _normalize_text(text)
    return text.strip()


def _short_dedup_key(text: str) -> str:
    """Key for short-text candidate grouping (whitespace + punctuation removed)."""
    text = _normalize_text(text).lower()
    text = _WS_RE.sub("", text)
    key = _SHORT_KEY_RE.sub("", text)
    key = _SHORT_KEY_DIGIT_RE.sub("0", key)
    if key:
        return key
    # Fallback for punctuation / symbol-only short texts: bucket by length to avoid huge groups.
    return f"__empty__{len(text) // 8}"


def _pow_u64(base: int, exp: int) -> np.uint64:
    mask = (1 << 64) - 1
    out = 1
    for _ in range(exp):
        out = (out * base) & mask
    return np.uint64(out)


def _poly_pows(n: int, base: int = 1315423911) -> np.ndarray:
    # [base^(n-1), ..., base^0] in uint64 overflow ring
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
    out = codepoints[:out_len] * pows[0]
    for i in range(1, n):
        out += codepoints[i : i + out_len] * pows[i]
    return out


def _sampled_mixed_char_ngrams(
    text: str,
    *,
    n: int,
    pows: np.ndarray,
    sample_bits: int,
    chunk_chars: int,
) -> np.ndarray:
    """Sample mixed char n-gram hashes over the **full** text (no head/tail truncation).

    For large texts, processes the string in `chunk_chars` character windows with an
    (n-1)-character overlap to keep cross-boundary n-grams.

    Sampling is deterministic by hash: keep hashes where low `sample_bits` are 0.
    This property is important for containment detection (D), because a shared
    shingle is either sampled in both docs or neither.
    """
    t = _normalize_for_signature(text)
    if len(t) < n:
        return np.empty(0, dtype=np.uint64)

    sb = int(sample_bits)
    if sb < 0 or sb > 20:
        raise ValueError("sample_bits must be in [0, 20]")
    mask = np.uint64((1 << sb) - 1) if sb > 0 else np.uint64(0)

    win = int(chunk_chars) if int(chunk_chars) > 0 else len(t)
    tail = ""
    parts: list[np.ndarray] = []
    for start in range(0, len(t), win):
        seg = t[start : start + win]
        if not seg:
            continue
        if tail:
            seg = tail + seg
        if len(seg) < n:
            tail = seg
            continue

        codepoints = np.frombuffer(seg.encode("utf-32le"), dtype=np.uint32).astype(
            np.uint64, copy=False
        )
        L = int(codepoints.shape[0])
        out_len = L - n + 1
        out = codepoints[:out_len] * pows[0]
        for i in range(1, n):
            out += codepoints[i : i + out_len] * pows[i]

        mixed = _mix64(out)
        if sb > 0:
            mixed = mixed[(mixed & mask) == np.uint64(0)]
        if mixed.size:
            parts.append(mixed)

        tail = seg[-(n - 1) :]

    if not parts:
        return np.empty(0, dtype=np.uint64)
    mixed_all = np.concatenate(parts)
    # Each chunk can emit duplicates (and df-count correctness relies on uniqueness per doc).
    return np.unique(mixed_all)


def _mix64(x: np.ndarray) -> np.ndarray:
    """SplitMix64 finalizer for better bit diffusion (vectorized)."""
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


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
    max_u64 = np.uint64(0xFFFFFFFFFFFFFFFF)
    min_hashes = np.full(perm_a.shape[0], max_u64, dtype=np.uint64)

    chunk_size = 2048
    for i in range(0, h.size, chunk_size):
        chunk = h[i : i + chunk_size]
        p_hashes = np.outer(chunk, perm_a) + perm_b
        min_hashes = np.minimum(min_hashes, p_hashes.min(axis=0))

    return min_hashes

def _jaccard_from_sorted_unique(a: np.ndarray, b: np.ndarray) -> float:
    """Compute Jaccard similarity between two sorted unique uint64 arrays."""
    if a.size == 0 or b.size == 0:
        return 0.0
    # Intersect via searchsorted (faster than np.intersect1d for moderate sizes).
    idx = np.searchsorted(b, a)
    mask = idx < b.size
    if not mask.any():
        return 0.0
    idx_clip = np.minimum(idx, b.size - 1)
    inter = int(np.count_nonzero(mask & (b[idx_clip] == a)))
    union = int(a.size + b.size - inter)
    if union <= 0:
        return 0.0
    return inter / float(union)


# -------------------------
# Template (E) primitives
# -------------------------


@with_resource_libraries("dedup_engine.py")
@with_python_requirements("xxhash", "rapidfuzz")
def udtf_extract_lines(
    row, line_min_len: int, line_max_len: int, max_lines: int, min_doc_len: int = 0
):
    """Yield (line_hash,) for candidate template lines."""
    import xxhash

    content = row[0]
    if not isinstance(content, str) or not content:
        return

    content = _normalize_text(content)
    if int(min_doc_len) > 0 and len(content) < int(min_doc_len):
        return
    emitted = 0
    for raw in _TEMPLATE_SPLIT_RE.split(content):
        s = _normalize_for_lines(raw)
        if not s:
            continue
        # Heuristic bounds: avoid tiny noise and ultra-long paragraphs.
        if int(line_min_len) <= len(s) <= int(line_max_len):
            key = _normalize_for_template_hash(s)
            if not key:
                continue
            h = xxhash.xxh64_intdigest(key.encode("utf-8"))
            yield (np.int64(np.uint64(h)),)
            emitted += 1
            if emitted >= int(max_lines):
                break


def discover_template_hashes(
    df: md.DataFrame,
    *,
    content_col: str,
    sample_frac: float = 0.02,
    min_count_in_sample: int = 200,
    max_templates: int = 5000,
    line_min_len: int = 20,
    line_max_len: int = 400,
    max_lines_per_doc: int = 200,
    min_doc_len: int = 200,
    seed: int = 42,
) -> set[int]:
    """Discover high-frequency line hashes (templates) from a sample and fetch to client."""
    sample_df = df[[content_col]].sample(frac=sample_frac, random_state=seed)
    lines_df = sample_df.mf.flatmap(
        udtf_extract_lines,
        dtypes={"line_hash": np.int64},
        raw=True,
        args=(line_min_len, line_max_len, max_lines_per_doc, min_doc_len),
    )

    counts_df = (
        lines_df.groupby("line_hash")
        .agg(cnt=md.NamedAgg("line_hash", "count"))
        .reset_index()
    )
    tmpl_df = counts_df[counts_df["cnt"] >= min_count_in_sample].sort_values(
        "cnt", ascending=False
    )[:max_templates]

    tmpl_pd = tmpl_df[["line_hash"]].execute().fetch()
    return {int(x) for x in tmpl_pd["line_hash"].tolist()}


def make_template_cleaner(
    template_hashes: set[int],
    *,
    line_min_len: int = 20,
    line_max_len: int = 400,
    short_len: int = 200,
    skip_short_docs: bool = True,
    boilerplate_head_segs: int = 80,
    boilerplate_tail_segs: int = 80,
) -> Callable:
    """Create an apply_chunk UDF that removes template lines by hash.

    Output columns: doc_id, content_clean, content_len, content_hash, short_key_hash
    """

    template_hashes_frozen = frozenset(template_hashes)

    @with_resource_libraries("dedup_engine.py")
    @with_python_requirements("xxhash", "rapidfuzz")
    def _clean_chunk(pdf):
        import xxhash

        def clean_one_raw(raw: str) -> str:
            if not isinstance(raw, str) or not raw:
                return ""
            if skip_short_docs and 0 < len(raw) < int(short_len):
                return raw

            segs = []
            for seg in _TEMPLATE_SPLIT_RE.split(raw):
                s = _normalize_for_lines(seg)
                if s:
                    segs.append(s)

            if not segs:
                return ""

            n = len(segs)
            head = max(0, int(boilerplate_head_segs))
            tail = max(0, int(boilerplate_tail_segs))

            kept = []
            all_norm = []
            for i, s in enumerate(segs):
                all_norm.append(s)

                # Boundary-only boilerplate stripping (improves A recall even when the
                # template is not globally frequent enough to be mined).
                if (i < head or i >= n - tail) and _is_boundary_boilerplate(s):
                    continue

                if line_min_len <= len(s) <= line_max_len:
                    key = _normalize_for_template_hash(s)
                    if key:
                        h = xxhash.xxh64_intdigest(key.encode("utf-8"))
                        if int(np.int64(np.uint64(h))) in template_hashes_frozen:
                            continue
                kept.append(s)
            # Avoid turning a whole document into empty text (which can cause
            # unintended all-drop in A/B/C scoring when a group is fully removed).
            if not kept and all_norm:
                kept = all_norm
            return "\n".join(kept).strip()

        out = pdf.copy()
        # NOTE: `content_len` is used downstream to decide the spec's short/long
        # branch (<200 vs >=200 chars). Use the raw normalized length so template
        # cleaning cannot flip short docs into the long-text pipeline (or vice versa).
        out["_raw_norm"] = out["content"].map(
            lambda x: _normalize_for_signature(x) if isinstance(x, str) else ""
        )
        out["content_len"] = out["_raw_norm"].map(
            lambda x: len(x) if isinstance(x, str) else 0
        )
        out["content_clean"] = out["_raw_norm"].map(clean_one_raw)
        out["content_hash"] = out["content_clean"].map(
            lambda x: np.int64(np.uint64(xxhash.xxh64_intdigest(x.encode("utf-8"))))
            if isinstance(x, str)
            else 0
        )
        out["short_key_hash"] = np.int64(0)
        short_mask = (out["content_len"] > 0) & (out["content_len"] < int(short_len))
        if short_mask.any():
            def _short_hash(s):
                if not isinstance(s, str) or not s:
                    return 0
                key = _short_dedup_key(s)
                if not key:
                    return 0
                return np.int64(np.uint64(xxhash.xxh64_intdigest(key.encode("utf-8"))))

            out.loc[short_mask, "short_key_hash"] = out.loc[short_mask, "content_clean"].map(_short_hash)
        out["short_key_hash"] = out["short_key_hash"].astype("int64")
        return out[["doc_id", "content_clean", "content_len", "content_hash", "short_key_hash"]]

    return _clean_chunk


# -------------------------
# Short-text (C) primitives
# -------------------------


def _levenshtein_distance_banded(a: str, b: str, max_dist: int) -> int:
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



@with_resource_libraries("dedup_engine.py")
def udf_short_drop_row(row, short_edit_threshold: float):
    """Return one-row tuple: (_rid, drop_int) for short-text dedup verification.

    Note: ODPS type inference around BOOL/TINYINT can be brittle in some engine
    paths. Returning an explicit int flag (0/1) avoids schema mismatch errors.
    """
    import math

    rid = int(row["_rid"])
    rep_rid = row.get("rep_rid")
    rep_rid = int(rep_rid) if rep_rid is not None else rid
    if rid == rep_rid:
        return (rid, 0)

    a = row.get("content_clean") or ""
    b = row.get("rep_text") or ""
    if not isinstance(a, str) or not isinstance(b, str):
        return (rid, 0)

    max_len = max(len(a), len(b))
    if max_len == 0:
        return (rid, 0)

    thresh = float(short_edit_threshold)
    max_dist = int((1.0 - thresh) * max_len + 1e-9)
    if abs(len(a) - len(b)) > max_dist:
        return (rid, 0)

    dist = _levenshtein_distance_banded(a, b, max_dist=max_dist)
    return (rid, int(dist <= max_dist))


@with_resource_libraries("dedup_engine.py")
def udf_short_drop_pair(row, short_edit_threshold: float):
    """Return one-row tuple: (_rid, rep_rid, drop_int) for short-text verification."""
    import math

    rid = int(row["_rid"])
    rep_rid = row.get("rep_rid")
    rep_rid = int(rep_rid) if rep_rid is not None else rid
    if rid == rep_rid:
        return (rid, rep_rid, 0)

    a = row.get("content_clean") or ""
    b = row.get("rep_text") or ""
    if not isinstance(a, str) or not isinstance(b, str):
        return (rid, rep_rid, 0)

    max_len = max(len(a), len(b))
    if max_len == 0:
        return (rid, rep_rid, 0)

    thresh = float(short_edit_threshold)
    max_dist = int((1.0 - thresh) * max_len + 1e-9)
    if abs(len(a) - len(b)) > max_dist:
        return (rid, rep_rid, 0)

    dist = _levenshtein_distance_banded(a, b, max_dist=max_dist)
    return (rid, rep_rid, int(dist <= max_dist))


def make_short_deduper(
    *,
    short_edit_threshold: float = 0.8,
) -> Callable:
    """Create an apply_chunk UDF that drops rows similar to group representative.

    Expected input columns:
      _rid, content_clean, rep_rid, rep_text

    Returns columns: _rid, drop
    """

    def _clean_chunk(pdf):
        thresh = float(short_edit_threshold)
        out = pdf[["_rid"]].copy()
        drops = []
        for _, r in pdf.iterrows():
            rid = int(r["_rid"])
            rep_rid = int(r["rep_rid"])
            if rid == rep_rid:
                drops.append(0)
                continue
            a = r.get("content_clean") or ""
            b = r.get("rep_text") or ""
            if not isinstance(a, str) or not isinstance(b, str):
                drops.append(0)
                continue
            max_len = max(len(a), len(b))
            if max_len == 0:
                drops.append(0)
                continue
            # Use ceil so borderline cases at the threshold are not skipped due to float rounding.
            max_dist = int((1.0 - thresh) * max_len + 1e-9)
            if abs(len(a) - len(b)) > max_dist:
                drops.append(0)
                continue
            dist = _levenshtein_distance_banded(a, b, max_dist=max_dist)
            drops.append(int(dist <= max_dist))
        out["drop"] = np.asarray(drops, dtype="int64")
        return out

    return _clean_chunk


def short_key_dedup(
    df: md.DataFrame,
    *,
    short_len: int = 200,
    short_edit_threshold: float = 0.8,
) -> md.DataFrame:
    """Deduplicate short texts (< short_len) by short_key_hash + edit similarity.

    Keeps one representative per short_key_hash (longest content_len, tie by smaller _rid),
    and drops other rows whose EditSim(rep, row) >= short_edit_threshold.
    """
    if "short_key_hash" not in df.dtypes.index:
        raise ValueError("short_key_hash column missing; compute it in cleaner first")

    df = df.reset_index(drop=False).rename(columns={"index": "_rid"})

    short_df = df[df["content_len"] < short_len]
    long_df = df[df["content_len"] >= short_len]

    rep = short_df.sort_values(
        ["short_key_hash", "content_len", "_rid"], ascending=[True, False, True]
    ).drop_duplicates(subset=["short_key_hash"], keep="first")
    rep = rep.rename(columns={"_rid": "rep_rid", "content_clean": "rep_text"})[
        ["short_key_hash", "rep_rid", "rep_text"]
    ]

    cand = short_df.merge(rep, on="short_key_hash", how="left")
    drop_dtypes = pd.Series({"_rid": "int64", "drop": "int64"})
    marks = cand.apply(
        udf_short_drop_row,
        axis=1,
        args=(short_edit_threshold,),
        result_type="expand",
        output_type="dataframe",
        dtypes=drop_dtypes,
    )

    kept_short = cand.merge(marks, on="_rid", how="left")
    kept_short = kept_short[(kept_short["drop"] != 1)].drop(
        columns=["rep_rid", "rep_text", "drop"]
    )

    out = md.concat([long_df.drop(columns=["_rid"]), kept_short.drop(columns=["_rid"])])
    return out.reset_index(drop=True)


def short_lsh_dedup(
    df: md.DataFrame,
    *,
    content_col: str = "content_clean",
    short_len: int = 200,
    short_edit_threshold: float = 0.8,
    # LSH (candidate recall)
    num_perm: int = 64,
    band_size: int = 4,
    min_band_votes: int = 4,
    seed: int = 42,
    max_chars: int = 200_000,
    short_ngram_n: int = 3,
    # Skew control
    bucket_top_k: int = 3,
    top_candidates: int = 3,
    max_bucket_df: int | None = 200_000,
    compress_iters: int = 8,
) -> md.DataFrame:
    """Deduplicate short texts (< short_len) via MinHash LSH candidates + edit-sim verification.

    Goal: boost C recall beyond strict short_key_hash bucketing, while keeping F safe
    via exact Levenshtein verification against the spec threshold.
    """
    if num_perm % band_size != 0:
        raise ValueError("num_perm must be divisible by band_size")

    df = df.reset_index(drop=False).rename(columns={"index": "_rid"})
    short_df = df[df["content_len"] < short_len]
    long_df = df[df["content_len"] >= short_len]

    if short_df.shape[0] == 0:
        return df.drop(columns=["_rid"]).reset_index(drop=True)

    buckets_df = short_df[["_rid", content_col, "content_len"]].mf.flatmap(
        udtf_lsh_bucket_keys,
        dtypes={
            "bucket_key": np.int64,
            "_rid": np.int64,
            "content_len": np.int32,
        },
        raw=True,
        args=(
            short_len,
            True,  # process_short
            band_size,
            max_chars,
            num_perm,
            seed,
            int(short_ngram_n),
        ),
    )

    k = max(1, int(bucket_top_k))
    if k > 8:
        k = 8

    base = 4294967296  # 2^32
    rid32 = (buckets_df["_rid"].astype(np.int64) % base).astype(np.int64)
    buckets_k = buckets_df.assign(_rid32=rid32)

    agg_kwargs: dict[str, md.NamedAgg] = {
        "df": md.NamedAgg("_rid", "count"),
        "rep_min": md.NamedAgg("_rid", "min"),
    }

    # Anchor #2: longest doc in the bucket (max content_len, tie by smaller rid).
    if k >= 2:
        max_len = int(short_len)
        lens = buckets_k["content_len"].astype(np.int64)
        len_cap = lens.case_when([(lens > max_len, max_len)]).astype(np.int64)
        len_rank = (max_len - len_cap).astype(np.int64)
        pack_long = (len_rank * base + buckets_k["_rid32"]).astype(np.int64)
        buckets_k = buckets_k.assign(_pack_long=pack_long)
        agg_kwargs["rep_long_pack"] = md.NamedAgg("_pack_long", "min")

    # Anchors #3..K: salted pseudo-random picks in the bucket (deterministic by rid).
    hmod = 2147483648  # 2^31
    rid_h = (buckets_k["_rid"].astype(np.int64) % hmod).astype(np.int64)
    for i in range(max(0, k - 2)):
        salt = 1000003 * (i + 1)
        h31 = ((rid_h * 1103515245 + salt) % hmod).astype(np.int64)
        pack = (h31 * base + buckets_k["_rid32"]).astype(np.int64)
        col = f"_pack_h{i}"
        buckets_k = buckets_k.assign(**{col: pack})
        agg_kwargs[f"rep_h{i}_pack"] = md.NamedAgg(col, "min")

    bucket_agg = buckets_k.groupby("bucket_key").agg(**agg_kwargs).reset_index()
    if max_bucket_df is not None:
        bucket_agg = bucket_agg[bucket_agg["df"] <= int(max_bucket_df)]

    reps = [bucket_agg[["bucket_key", "rep_min"]].rename(columns={"rep_min": "rep_rid"})]
    if k >= 2:
        reps.append(
            bucket_agg.assign(rep_rid=(bucket_agg["rep_long_pack"] % base).astype(np.int64))[
                ["bucket_key", "rep_rid"]
            ]
        )
    for i in range(max(0, k - 2)):
        col = f"rep_h{i}_pack"
        reps.append(
            bucket_agg.assign(rep_rid=(bucket_agg[col] % base).astype(np.int64))[
                ["bucket_key", "rep_rid"]
            ]
        )
    reps = md.concat(reps).drop_duplicates(subset=["bucket_key", "rep_rid"], keep="first")
    reps = reps.rename(columns={"bucket_key": "bk"})

    cand = buckets_df.merge(reps, left_on="bucket_key", right_on="bk", how="inner")[["_rid", "rep_rid"]]
    cand = cand[cand["_rid"] != cand["rep_rid"]]

    # Normalize pair direction so parent id is always smaller (avoids cycles).
    cand["src"] = cand["_rid"].case_when([(cand["_rid"] < cand["rep_rid"], cand["rep_rid"])]).astype(
        np.int64
    )
    cand["dst"] = cand["_rid"].case_when([(cand["_rid"] > cand["rep_rid"], cand["rep_rid"])]).astype(
        np.int64
    )
    cand = cand[cand["src"] != cand["dst"]][["src", "dst"]]

    votes = cand.groupby(["src", "dst"]).agg(votes=md.NamedAgg("dst", "count")).reset_index()
    votes = votes[votes["votes"] >= int(min_band_votes)]
    if votes.shape[0] == 0:
        out = md.concat([long_df.drop(columns=["_rid"]), short_df.drop(columns=["_rid"])])
        return out.reset_index(drop=True)

    # Verify only top-N candidate parents per doc to keep costs bounded.
    votes = votes.sort_values(["src", "votes", "dst"], ascending=[True, False, True])
    votes["cand_rank"] = votes.groupby("src").cumcount()
    to_verify = votes[votes["cand_rank"] < int(top_candidates)].rename(
        columns={"src": "_rid", "dst": "rep_rid"}
    )

    child_text = short_df[["_rid", content_col]].rename(columns={content_col: "content_clean"})
    rep_text = short_df[["_rid", content_col]].rename(
        columns={"_rid": "rep_rid", content_col: "rep_text"}
    )
    to_verify = to_verify.merge(child_text, on="_rid", how="left")
    to_verify = to_verify.merge(rep_text, on="rep_rid", how="left")

    drop_dtypes = pd.Series({"_rid": "int64", "rep_rid": "int64", "drop": "int64"})
    marks = to_verify.apply(
        udf_short_drop_pair,
        axis=1,
        args=(short_edit_threshold,),
        result_type="expand",
        output_type="dataframe",
        dtypes=drop_dtypes,
    )
    to_verify = to_verify.merge(marks, on=["_rid", "rep_rid"], how="left")
    verified = to_verify[to_verify["drop"] == 1]
    if verified.shape[0] == 0:
        out = md.concat([long_df.drop(columns=["_rid"]), short_df.drop(columns=["_rid"])])
        return out.reset_index(drop=True)

    # IMPORTANT: EditSim>=threshold is **not transitive**. Picking a single "best"
    # parent by votes can fragment a true connected component into multiple roots,
    # hurting C recall. Prefer the *smallest* verified parent id per child, which
    # empirically improves connectivity and converges quickly under pointer-jumping.
    parent = (
        verified.groupby("_rid")
        .agg(parent=md.NamedAgg("rep_rid", "min"))
        .reset_index()
    )

    for _ in range(int(compress_iters)):
        parent = parent.merge(
            parent.rename(columns={"_rid": "parent", "parent": "grandparent"})[
                ["parent", "grandparent"]
            ],
            on="parent",
            how="left",
        )
        parent["parent"] = parent["parent"].case_when(
            [(parent["grandparent"].notnull(), parent["grandparent"])]
        ).astype(np.int64)
        parent = parent[["_rid", "parent"]]

    roots = parent.rename(columns={"parent": "root"})
    short_df = short_df.merge(roots, on="_rid", how="left")
    short_df["root"] = short_df["_rid"].case_when([(short_df["root"].notnull(), short_df["root"])]).astype(
        np.int64
    )

    short_df = short_df.sort_values(["root", "content_len", "_rid"], ascending=[True, False, True])
    kept_short = short_df.drop_duplicates(subset=["root"], keep="first").drop(columns=["_rid", "root"])

    out = md.concat([long_df.drop(columns=["_rid"]), kept_short])
    return out.reset_index(drop=True)


# -------------------------
# Near-dup (A/B/C) primitives
# -------------------------


@with_resource_libraries("dedup_engine.py")
@with_python_requirements("xxhash", "rapidfuzz")
def udtf_lsh_bands(
    row,
    short_len: int,
    process_short: bool,
    band_size: int,
    max_chars: int,
    num_perm: int,
    seed: int,
    short_ngram_n: int = 3,
):
    """Yield (text_type, band_idx, band_hash, _rid, content_len) for LSH voting."""
    import xxhash

    rid = int(row[0])
    content = row[1]
    content_len = int(row[2]) if row[2] is not None else 0
    if not isinstance(content, str) or not content:
        return

    if content_len < short_len:
        if not process_short:
            return
        text_type = 0
        # Short texts are judged by edit similarity (Levenshtein). We use a
        # char n-gram MinHash as a *candidate generator* (recall), then verify
        # with exact Levenshtein at the spec threshold.
        perm_a, perm_b, pows2, pows3, _ = _get_lsh_params(num_perm, seed)
        n = int(short_ngram_n)
        if n == 2:
            hashes = _char_ngram_hashes(content, n=2, pows=pows2, max_chars=max_chars)
        else:
            # Default to trigram (n=3) for better bucket purity.
            hashes = _char_ngram_hashes(content, n=3, pows=pows3, max_chars=max_chars)
    else:
        text_type = 1
        perm_a, perm_b, _, _, pows5 = _get_lsh_params(num_perm, seed)
        hashes = _char_ngram_hashes(content, n=5, pows=pows5, max_chars=max_chars)

    sig = _minhash_signature(
        hashes, perm_a=perm_a, perm_b=perm_b
    )
    if sig is None:
        return

    sig_bytes = sig.byteswap().tobytes()
    num_bands = sig.shape[0] // band_size
    for b in range(num_bands):
        start = b * band_size * 8
        end = (b + 1) * band_size * 8
        bh = xxhash.xxh64_intdigest(sig_bytes[start:end])
        yield (
            np.int8(text_type),
            np.int16(b),
            np.int64(np.uint64(bh)),
            np.int64(rid),
            np.int32(content_len),
        )


@with_resource_libraries("dedup_engine.py")
@with_python_requirements("xxhash", "rapidfuzz")
def udtf_lsh_bucket_keys(
    row,
    short_len: int,
    process_short: bool,
    band_size: int,
    max_chars: int,
    num_perm: int,
    seed: int,
    short_ngram_n: int = 3,
):
    """Yield (bucket_key, _rid, content_len) for LSH voting.

    `bucket_key` mixes (text_type, band_idx, band_hash) into a single int64 so we
    can group / join on a single key. This avoids ODPS SQL ambiguity bugs when
    combining multiple join keys produced by UDTFs.
    """
    import xxhash

    rid = int(row[0])
    content = row[1]
    content_len = int(row[2]) if row[2] is not None else 0
    if not isinstance(content, str) or not content:
        return

    if content_len < short_len:
        if not process_short:
            return
        text_type = 0
        # Same rationale as `udtf_lsh_bands` (see its comment).
        perm_a, perm_b, pows2, pows3, _ = _get_lsh_params(num_perm, seed)
        n = int(short_ngram_n)
        if n == 2:
            hashes = _char_ngram_hashes(content, n=2, pows=pows2, max_chars=max_chars)
        else:
            hashes = _char_ngram_hashes(content, n=3, pows=pows3, max_chars=max_chars)
    else:
        text_type = 1
        perm_a, perm_b, _, _, pows5 = _get_lsh_params(num_perm, seed)
        hashes = _char_ngram_hashes(content, n=5, pows=pows5, max_chars=max_chars)

    sig = _minhash_signature(hashes, perm_a=perm_a, perm_b=perm_b)
    if sig is None:
        return

    sig_bytes = sig.byteswap().tobytes()
    num_bands = sig.shape[0] // band_size

    # Two fixed odd constants for 64-bit mixing (splitmix64-style).
    c1 = np.uint64(0x9E3779B97F4A7C15)
    c2 = np.uint64(0xBF58476D1CE4E5B9)

    for b in range(num_bands):
        start = b * band_size * 8
        end = (b + 1) * band_size * 8
        bh = np.uint64(xxhash.xxh64_intdigest(sig_bytes[start:end]))
        bk = bh ^ (np.uint64(b) * c1) ^ (np.uint64(text_type) * c2)
        yield (np.int64(bk), np.int64(rid), np.int32(content_len))


def lsh_dedup(
    df: md.DataFrame,
    *,
    content_col: str = "content_clean",
    short_len: int = 200,
    process_short: bool = True,
    num_perm: int = 128,
    band_size: int = 4,
    min_band_votes: int = 6,
    bucket_top_k: int = 3,
    max_bucket_df: int | None = 20000,
    len_ratio_min: float = 0.0,
    seed: int = 42,
    max_chars: int = 200_000,
    short_ngram_n: int = 3,
    compress_iters: int = 10,
    verify_jaccard: bool = False,
    verify_threshold: float = 0.8,
    verify_top_candidates: int = 2,
    verify_sample_bits: int = 6,
    verify_exact_max_len: int = 5000,
) -> md.DataFrame:
    """Document-level near-duplicate removal via MinHash LSH voting.

    Returns a DataFrame containing one representative per duplicate component.
    Representative selection: max content length, tie-breaker by smaller _rid.
    """
    if num_perm % band_size != 0:
        raise ValueError("num_perm must be divisible by band_size")

    df = df.reset_index(drop=False).rename(columns={"index": "_rid"})

    buckets_df = df[["_rid", content_col, "content_len"]].mf.flatmap(
        udtf_lsh_bucket_keys,
        dtypes={
            "bucket_key": np.int64,
            "_rid": np.int64,
            "content_len": np.int32,
        },
        raw=True,
        args=(
            short_len,
            process_short,
            band_size,
            max_chars,
            num_perm,
            seed,
            int(short_ngram_n),
        ),
    )

    k = max(1, int(bucket_top_k))
    if k > 8:
        # Guardrail: keep join fanout bounded; users can increase via multiple passes if needed.
        k = 8

    # Scalable star-join with multiple deterministic "anchors" per bucket.
    #
    # Why: with only 1 representative per bucket, recall can suffer when the chosen
    # representative is not a good match for many members of the bucket (especially
    # under collisions / multi-cluster buckets). Multiple anchors stays O(N) while
    # boosting connectivity.
    #
    # Implementation detail: avoid per-bucket full sorts (too expensive at 100GB).
    # We select anchors via groupby-min over packed int64 keys.
    #
    # NOTE: Do NOT use bitwise ops here: MaxCompute SQL treats `&` as boolean AND.
    # Use modulo-based packing instead.
    base = 4294967296  # 2^32
    hmod = 2147483648  # 2^31 (keeps packed values within signed int64 range)

    rid32 = (buckets_df["_rid"].astype(np.int64) % base).astype(np.int64)
    buckets_k = buckets_df.assign(_rid32=rid32)

    agg_kwargs: dict[str, md.NamedAgg] = {
        "df": md.NamedAgg("_rid", "count"),
        "rep_min": md.NamedAgg("_rid", "min"),
    }

    # Anchor #2: longest doc in the bucket (max content_len, tie by smaller rid).
    if k >= 2:
        max_len = int(max_chars)
        lens = buckets_k["content_len"].astype(np.int64)
        len_cap = lens.case_when([(lens > max_len, max_len)]).astype(np.int64)
        len_rank = (max_len - len_cap).astype(np.int64)
        pack_long = (len_rank * base + buckets_k["_rid32"]).astype(np.int64)
        buckets_k = buckets_k.assign(_pack_long=pack_long)
        agg_kwargs["rep_long_pack"] = md.NamedAgg("_pack_long", "min")

    # Anchors #3..K: salted pseudo-random picks in the bucket (deterministic by rid).
    rid_h = (buckets_k["_rid"].astype(np.int64) % hmod).astype(np.int64)
    for i in range(max(0, k - 2)):
        salt = 1000003 * (i + 1)
        h31 = ((rid_h * 1103515245 + salt) % hmod).astype(np.int64)
        pack = (h31 * base + buckets_k["_rid32"]).astype(np.int64)
        col = f"_pack_h{i}"
        buckets_k = buckets_k.assign(**{col: pack})
        agg_kwargs[f"rep_h{i}_pack"] = md.NamedAgg(col, "min")

    bucket_agg = buckets_k.groupby("bucket_key").agg(**agg_kwargs).reset_index()
    if max_bucket_df is not None:
        bucket_agg = bucket_agg[bucket_agg["df"] <= int(max_bucket_df)]

    reps = [bucket_agg[["bucket_key", "rep_min"]].rename(columns={"rep_min": "rep_id"})]
    if k >= 2:
        reps.append(
            bucket_agg.assign(rep_id=(bucket_agg["rep_long_pack"] % base).astype(np.int64))[["bucket_key", "rep_id"]]
        )
    for i in range(max(0, k - 2)):
        col = f"rep_h{i}_pack"
        reps.append(
            bucket_agg.assign(rep_id=(bucket_agg[col] % base).astype(np.int64))[["bucket_key", "rep_id"]]
        )
    reps_df = md.concat(reps).drop_duplicates(subset=["bucket_key", "rep_id"], keep="first")

    cand = buckets_df.merge(reps_df, on="bucket_key", how="inner")[["_rid", "rep_id"]]
    cand = cand[cand["_rid"] != cand["rep_id"]]

    # Normalize edge direction so parent id is always smaller (avoids cycles).
    cand["src"] = cand["_rid"].case_when([(cand["_rid"] < cand["rep_id"], cand["rep_id"])]).astype(
        np.int64
    )
    cand["dst"] = cand["_rid"].case_when([(cand["_rid"] > cand["rep_id"], cand["rep_id"])]).astype(
        np.int64
    )
    cand = cand[cand["src"] != cand["dst"]][["src", "dst"]]

    votes = cand.groupby(["src", "dst"]).agg(votes=md.NamedAgg("dst", "count")).reset_index()
    edges = votes[votes["votes"] >= int(min_band_votes)]

    if float(len_ratio_min) > 0.0 and edges.shape[0] > 0:
        # Cheap precision guard: long near-dups tend to have similar cleaned lengths.
        # This helps when we relax LSH thresholds for better recall (A/B).
        lens = df[["_rid", "content_len"]].rename(columns={"_rid": "id", "content_len": "len"}).astype(
            np.int64
        )
        edges = edges.merge(lens.rename(columns={"id": "src", "len": "src_len"}), on="src", how="left")
        edges = edges.merge(lens.rename(columns={"id": "dst", "len": "dst_len"}), on="dst", how="left")
        min_len = edges["src_len"].case_when([(edges["src_len"] > edges["dst_len"], edges["dst_len"])])
        max_len = edges["src_len"].case_when([(edges["src_len"] < edges["dst_len"], edges["dst_len"])])
        ratio = min_len.astype(np.float64) / max_len.astype(np.float64)
        edges = edges[ratio >= float(len_ratio_min)][["src", "dst", "votes"]]

    if bool(verify_jaccard) and edges.shape[0] > 0:
        # Verify top-N candidate parents per doc via Jaccard on (sampled) 5-gram hashes.
        edges = edges.sort_values(["src", "votes", "dst"], ascending=[True, False, True])
        edges["cand_rank"] = edges.groupby("src").cumcount()
        to_verify = edges[edges["cand_rank"] < int(max(1, verify_top_candidates))].rename(
            columns={"src": "_rid", "dst": "parent"}
        )

        child_text = df[["_rid", content_col, "content_len"]].rename(
            columns={content_col: "child_text", "content_len": "child_len"}
        )
        parent_text = df[["_rid", content_col, "content_len"]].rename(
            columns={"_rid": "parent", content_col: "parent_text", "content_len": "parent_len"}
        )
        to_verify = to_verify.merge(child_text, on="_rid", how="left")
        to_verify = to_verify.merge(parent_text, on="parent", how="left")

        verifier = make_jaccard_verifier(
            threshold=float(verify_threshold),
            chunk_chars=int(max_chars),
            sample_bits=int(verify_sample_bits),
            exact_max_len=int(verify_exact_max_len),
        )
        drop_dtypes = pd.Series({"_rid": "int64", "parent": "int64", "drop": "int64"})
        marks = to_verify.mf.apply_chunk(
            verifier,
            output_type="dataframe",
            dtypes=drop_dtypes,
            batch_rows=50,
            skip_infer=True,
            index=to_verify.index,
        )
        to_verify = to_verify.merge(marks, on=["_rid", "parent"], how="left")
        verified = to_verify[to_verify["drop"] == 1]
        if verified.shape[0] == 0:
            parent = edges.head(0)[["src", "dst"]].rename(columns={"src": "_rid", "dst": "parent"})
        else:
            parent = (
                verified.sort_values(["_rid", "votes", "parent"], ascending=[True, False, True])
                .drop_duplicates(subset=["_rid"], keep="first")[["_rid", "parent"]]
            )
    else:
        parent = (
            edges.sort_values(["src", "votes", "dst"], ascending=[True, False, True])
            .drop_duplicates(subset=["src"], keep="first")[["src", "dst"]]
            .rename(columns={"src": "_rid", "dst": "parent"})
        )

    # Pointer-jumping compression on the parent table itself.
    for _ in range(compress_iters):
        parent = parent.merge(
            parent.rename(columns={"_rid": "parent", "parent": "grandparent"})[
                ["parent", "grandparent"]
            ],
            on="parent",
            how="left",
        )
        parent["parent"] = parent["parent"].case_when(
            [(parent["grandparent"].notnull(), parent["grandparent"])]
        ).astype(np.int64)
        parent = parent[["_rid", "parent"]]

    roots = parent.rename(columns={"parent": "root"})
    df = df.merge(roots, on="_rid", how="left")
    df["root"] = df["_rid"].case_when([(df["root"].notnull(), df["root"])]).astype(
        np.int64
    )

    df = df.sort_values(["root", "content_len", "_rid"], ascending=[True, False, True])
    return df.drop_duplicates(subset=["root"], keep="first").drop(columns=["_rid", "root"])


def dedup_abc(
    df: md.DataFrame,
    *,
    content_col: str = "content_clean",
    short_len: int = 200,
    short_edit_threshold: float = 0.8,
    # C recall booster (short LSH + edit verify)
    short_lsh_num_perm: int = 64,
    short_lsh_band_size: int = 4,
    short_lsh_min_band_votes: int = 4,
    short_lsh_ngram_n: int = 3,
    short_lsh_bucket_top_k: int = 3,
    short_lsh_top_candidates: int = 3,
    short_lsh_max_bucket_df: int | None = 200_000,
    # LSH
    num_perm: int = 128,
    band_size: int = 4,
    min_band_votes: int = 6,
    lsh_bucket_top_k: int = 3,
    lsh_max_bucket_df: int | None = 20000,
    # Long-text precision guard
    long_verify_jaccard: bool = False,
    long_verify_threshold: float = 0.8,
    long_verify_top_candidates: int = 2,
    long_verify_sample_bits: int = 6,
    long_verify_exact_max_len: int = 5000,
    long_len_ratio_min: float = 0.0,
    seed: int = 42,
    max_chars: int = 200_000,
) -> md.DataFrame:
    """Run C (short) then A/B (long) document-level dedup.

    - Short texts: short_key_hash + (optional) short MinHash-LSH candidates + edit-sim verification.
    - Long texts: MinHash LSH band-voting.
    """
    df = short_key_dedup(
        df,
        short_len=short_len,
        short_edit_threshold=short_edit_threshold,
    )
    df = short_lsh_dedup(
        df,
        content_col=content_col,
        short_len=short_len,
        short_edit_threshold=short_edit_threshold,
        num_perm=short_lsh_num_perm,
        band_size=short_lsh_band_size,
        min_band_votes=short_lsh_min_band_votes,
        seed=seed,
        max_chars=max_chars,
        short_ngram_n=short_lsh_ngram_n,
        bucket_top_k=short_lsh_bucket_top_k,
        top_candidates=short_lsh_top_candidates,
        max_bucket_df=short_lsh_max_bucket_df,
    )
    return lsh_dedup(
        df,
        content_col=content_col,
        short_len=short_len,
        process_short=False,
        num_perm=num_perm,
        band_size=band_size,
        min_band_votes=min_band_votes,
        bucket_top_k=lsh_bucket_top_k,
        max_bucket_df=lsh_max_bucket_df,
        len_ratio_min=long_len_ratio_min,
        verify_jaccard=long_verify_jaccard,
        verify_threshold=long_verify_threshold,
        verify_top_candidates=long_verify_top_candidates,
        verify_sample_bits=long_verify_sample_bits,
        verify_exact_max_len=long_verify_exact_max_len,
        seed=seed,
        max_chars=max_chars,
    )


# -------------------------
# Containment (D) primitives
# -------------------------


_CACHED_POWS5 = None
_CACHED_POWS2 = None
_CACHED_POWS3 = None
_CACHED_LSH_PERMS = None


@with_resource_libraries("dedup_engine.py")
def udtf_sampled_shingles(
    row,
    sample_bits: int,
    max_chars: int,
):
    """Yield (shingle_hash, _rid) for containment detection (sampled + mixed)."""
    global _CACHED_POWS5

    if _CACHED_POWS5 is None:
        _CACHED_POWS5 = _poly_pows(5)
    pows5 = _CACHED_POWS5

    rid = int(row[0])
    content = row[1]
    if not isinstance(content, str) or not content:
        return

    # NOTE: For D (containment), head/tail truncation can easily miss children that
    # are excerpts from the middle of a long parent. Instead, scan the full text in
    # fixed-size windows (controlled by max_chars) and sample deterministically.
    sampled = _sampled_mixed_char_ngrams(
        content,
        n=5,
        pows=pows5,
        sample_bits=int(sample_bits),
        chunk_chars=int(max_chars),
    )
    if sampled.size == 0:
        return

    for h in sampled:
        yield (np.int64(np.uint64(h)), np.int64(rid))


def remove_contained_children(
    df: md.DataFrame,
    *,
    content_col: str = "content_clean",
    containment_min_len: int = 800,
    min_child_samples: int = 6,
    max_shingle_df: int = 50,
    sample_bits: int = 7,  # 1/128
    parent_top_k: int = 10,
    containment_ratio: float = 0.92,
    parent_min_ratio: float = 1.2,
    max_chars: int = 200_000,
    verify_exact: bool = False,
    candidate_ratio: float = 0.6,
    verify_top_k: int = 1,
) -> md.DataFrame:
    """Remove (delete) contained child documents, keep parents.

    Uses sampled 5-gram hashes as an approximate containment signal.

    Implementation detail (distributed-friendly):
    - Drop very common shingles (df > max_shingle_df).
    - For each shingle, keep the top-k longest docs as parent candidates.
    - A child is removed if >= containment_ratio of its kept sampled shingles
      co-occur with the same longer parent.
    - Optional precision guard: parent_len >= child_len * parent_min_ratio.

    Performance note:
    - `max_chars` controls the *window size* used for shingle extraction (not a
      head/tail truncation). Using windows prevents huge temporary arrays while
      still covering the full document, which is important for D.
    """
    df = df.reset_index(drop=False).rename(columns={"index": "_rid"})
    long_df = df[df["content_len"] >= containment_min_len]
    short_df = df[df["content_len"] < containment_min_len]

    sh_df = long_df[["_rid", content_col]].mf.flatmap(
        udtf_sampled_shingles,
        dtypes={"shingle_hash": np.int64, "_rid": np.int64},
        raw=True,
        args=(sample_bits, max_chars),
    )

    # Compute shingle DF, then drop globally frequent shingles to reduce noise / skew.
    df_cnt = (
        sh_df.groupby("shingle_hash")
        .agg(df=md.NamedAgg("_rid", "count"))
        .reset_index()
    )
    sh_df = sh_df.merge(df_cnt, on="shingle_hash", how="left")
    sh_df = sh_df[sh_df["df"] <= max_shingle_df]

    # Denominator: all sampled shingles after dropping high-DF ones (includes df==1).
    child_total = (
        sh_df.groupby("_rid")
        .agg(child_total=md.NamedAgg("shingle_hash", "count"))
        .reset_index()
    )

    sh_inf = sh_df[sh_df["df"] >= 2]
    sh_len = sh_inf.merge(long_df[["_rid", "content_len"]], on="_rid", how="left")

    # Parent candidates: top-k longest docs per shingle.
    sh_len = sh_len.sort_values(
        ["shingle_hash", "content_len", "_rid"], ascending=[True, False, True]
    )
    sh_len["rank"] = sh_len.groupby("shingle_hash").cumcount()
    parents = sh_len[sh_len["rank"] < parent_top_k][["shingle_hash", "_rid"]].rename(
        columns={"_rid": "parent_id"}
    )

    pairs = sh_len.merge(parents, on="shingle_hash", how="inner")[["_rid", "parent_id", "shingle_hash"]]
    pairs = pairs[pairs["_rid"] != pairs["parent_id"]]

    shared = (
        pairs.groupby(["_rid", "parent_id"])
        .agg(shared_cnt=md.NamedAgg("shingle_hash", "count"))
        .reset_index()
    )
    shared = shared.merge(child_total, on="_rid", how="left")
    shared = shared.merge(
        long_df[["_rid", "content_len"]].rename(
            columns={"_rid": "parent_id", "content_len": "parent_len"}
        ),
        on="parent_id",
        how="left",
    )
    shared = shared.merge(
        long_df[["_rid", "content_len"]].rename(columns={"content_len": "child_len"}),
        on="_rid",
        how="left",
    )

    shared["ratio_est"] = shared["shared_cnt"] / shared["child_total"]
    cand_ratio = float(candidate_ratio) if bool(verify_exact) else float(containment_ratio)
    candidates = shared[
        (shared["child_total"] >= min_child_samples)
        & (shared["ratio_est"] >= cand_ratio)
        & (shared["parent_len"] > shared["child_len"])
        & (shared["parent_len"] >= (shared["child_len"] * float(parent_min_ratio)))
    ]
    candidates = candidates.sort_values(
        ["_rid", "ratio_est", "shared_cnt", "parent_len"],
        ascending=[True, False, False, False],
    )

    if verify_exact:
        top_k = int(verify_top_k)
        if top_k <= 0:
            top_k = 1
        candidates["cand_rank"] = candidates.groupby("_rid").cumcount()
        candidates = candidates[candidates["cand_rank"] < top_k]
    else:
        candidates = candidates.drop_duplicates(subset=["_rid"], keep="first")

    if verify_exact:
        verifier = make_containment_verifier(
            threshold=float(containment_ratio),
            chunk_chars=int(max_chars),
        )
        child_text = long_df[["_rid", content_col]].rename(columns={content_col: "child_text"})
        parent_text = long_df[["_rid", content_col]].rename(
            columns={"_rid": "parent_id", content_col: "parent_text"}
        )
        to_verify = candidates[["_rid", "parent_id"]].merge(child_text, on="_rid", how="left")
        to_verify = to_verify.merge(parent_text, on="parent_id", how="left")

        drop_dtypes = pd.Series({"_rid": "int64", "drop": "int64"})
        marks = to_verify.mf.apply_chunk(
            verifier,
            output_type="dataframe",
            dtypes=drop_dtypes,
            batch_rows=50,
            skip_infer=True,
            index=to_verify.index,
        )
        contained = marks[marks["drop"] == 1][["_rid"]].drop_duplicates(subset=["_rid"], keep="first")
    else:
        contained = candidates[["_rid"]]

    # Avoid `merge(..., indicator=True)` (unsupported on MCSQL engine). Also avoid
    # introducing small integer constants that might cause type mismatch on MCSQL.
    contained = contained.rename(columns={"_rid": "_rid_drop"})
    marked_long = long_df.merge(contained, left_on="_rid", right_on="_rid_drop", how="left")
    kept_long = marked_long[marked_long["_rid_drop"].isnull()].drop(columns=["_rid_drop", "_rid"])

    return md.concat([kept_long, short_df.drop(columns=["_rid"])]).reset_index(drop=True)


def make_containment_verifier(
    *,
    threshold: float = 0.9,
    chunk_chars: int = 200_000,
) -> Callable:
    """Chunk UDF: compute containment(child, parent) >= threshold using mixed 5-gram hashes.

    Expected input columns:
      _rid, parent_id, child_text, parent_text

    Returns columns:
      _rid, drop (int 0/1)
    """

    @with_resource_libraries("dedup_engine.py")
    def _verify_chunk(pdf):
        global _CACHED_POWS5

        if _CACHED_POWS5 is None:
            _CACHED_POWS5 = _poly_pows(5)
        pows5 = _CACHED_POWS5

        thr = float(threshold)
        win = int(chunk_chars)
        parent_cache: dict[int, np.ndarray] = {}

        out = pdf[["_rid"]].copy()
        drops: list[int] = []
        for _, r in pdf.iterrows():
            rid = int(r.get("_rid"))
            pid = r.get("parent_id")
            try:
                pid_i = int(pid) if pid is not None else -1
            except Exception:
                pid_i = -1
            child = r.get("child_text") or ""
            parent = r.get("parent_text") or ""
            if not isinstance(child, str) or not isinstance(parent, str) or pid_i < 0:
                drops.append(0)
                continue

            child_h = _sampled_mixed_char_ngrams(
                child,
                n=5,
                pows=pows5,
                sample_bits=0,
                chunk_chars=win,
            )
            if child_h.size == 0:
                drops.append(0)
                continue

            parent_h = parent_cache.get(pid_i)
            if parent_h is None:
                parent_h = _sampled_mixed_char_ngrams(
                    parent,
                    n=5,
                    pows=pows5,
                    sample_bits=0,
                    chunk_chars=win,
                )
                parent_cache[pid_i] = parent_h
            if parent_h.size == 0:
                drops.append(0)
                continue

            idx = np.searchsorted(parent_h, child_h)
            mask = idx < parent_h.size
            if not mask.any():
                drops.append(0)
                continue
            idx_clip = np.minimum(idx, parent_h.size - 1)
            shared = int(np.count_nonzero(mask & (parent_h[idx_clip] == child_h)))
            ratio = shared / float(child_h.size)
            drops.append(int(ratio >= thr))

        out["drop"] = np.asarray(drops, dtype="int64")
        return out[["_rid", "drop"]]

    return _verify_chunk


def make_jaccard_verifier(
    *,
    threshold: float = 0.8,
    chunk_chars: int = 200_000,
    sample_bits: int = 6,
    exact_max_len: int = 5000,
) -> Callable:
    """Chunk UDF: compute Jaccard(child, parent) >= threshold using mixed 5-gram hashes.

    Expected input columns:
      _rid, parent, child_text, parent_text, child_len, parent_len

    Returns columns:
      _rid, parent, drop (int 0/1)
    """

    @with_resource_libraries("dedup_engine.py")
    def _verify_chunk(pdf):
        global _CACHED_POWS5

        if _CACHED_POWS5 is None:
            _CACHED_POWS5 = _poly_pows(5)
        pows5 = _CACHED_POWS5

        thr = float(threshold)
        win = int(chunk_chars)
        sb_default = int(sample_bits)
        if sb_default < 0:
            sb_default = 0
        if sb_default > 20:
            sb_default = 20
        exact_max = int(exact_max_len)
        if exact_max < 0:
            exact_max = 0

        # Cache per (parent_id, sample_bits) to reuse parent sets within the chunk.
        parent_cache: dict[tuple[int, int], np.ndarray] = {}

        out = pdf[["_rid", "parent"]].copy()
        drops: list[int] = []
        for _, r in pdf.iterrows():
            rid = int(r.get("_rid"))
            pid = r.get("parent")
            try:
                pid_i = int(pid) if pid is not None else -1
            except Exception:
                pid_i = -1
            child = r.get("child_text") or ""
            parent = r.get("parent_text") or ""
            child_len = r.get("child_len")
            parent_len = r.get("parent_len")
            try:
                clen = int(child_len) if child_len is not None else 0
            except Exception:
                clen = 0
            try:
                plen = int(parent_len) if parent_len is not None else 0
            except Exception:
                plen = 0

            if not isinstance(child, str) or not isinstance(parent, str) or pid_i < 0:
                drops.append(0)
                continue

            # For small docs, do exact set Jaccard (sample_bits=0) for stability.
            sb = 0 if max(clen, plen) <= exact_max else sb_default

            child_h = _sampled_mixed_char_ngrams(
                child,
                n=5,
                pows=pows5,
                sample_bits=sb,
                chunk_chars=win,
            )
            if child_h.size == 0:
                drops.append(0)
                continue

            key = (pid_i, sb)
            parent_h = parent_cache.get(key)
            if parent_h is None:
                parent_h = _sampled_mixed_char_ngrams(
                    parent,
                    n=5,
                    pows=pows5,
                    sample_bits=sb,
                    chunk_chars=win,
                )
                parent_cache[key] = parent_h
            if parent_h.size == 0:
                drops.append(0)
                continue

            j = _jaccard_from_sorted_unique(child_h, parent_h)
            drops.append(int(j >= thr))

        out["drop"] = np.asarray(drops, dtype="int64")
        return out[["_rid", "parent", "drop"]]

    return _verify_chunk


def _get_lsh_params(
    num_perm: int,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build / reuse expensive constants in MaxCompute UDF runtime."""
    global _CACHED_POWS2, _CACHED_POWS3, _CACHED_POWS5, _CACHED_LSH_PERMS

    if _CACHED_POWS2 is None:
        _CACHED_POWS2 = _poly_pows(2)

    if _CACHED_POWS3 is None:
        _CACHED_POWS3 = _poly_pows(3)
    if _CACHED_POWS5 is None:
        _CACHED_POWS5 = _poly_pows(5)

    if _CACHED_LSH_PERMS is None or _CACHED_LSH_PERMS[0] != (num_perm, seed):
        perm_a, perm_b = _make_permutations(num_perm, seed)
        _CACHED_LSH_PERMS = ((num_perm, seed), perm_a, perm_b)

    _, perm_a, perm_b = _CACHED_LSH_PERMS
    return perm_a, perm_b, _CACHED_POWS2, _CACHED_POWS3, _CACHED_POWS5

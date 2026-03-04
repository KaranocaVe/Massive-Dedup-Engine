#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import random
import re
import sys
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import xxhash
from rapidfuzz.distance import Levenshtein

_REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT))

from Analysis.scoring.spec_score import ScoreBreakdown, score_output  # noqa: E402

_WS_RE = re.compile(r"\s+")
_SHORT_KEY_RE = re.compile(r"[^\w]+", flags=re.UNICODE)
_TEMPLATE_SPLIT_RE = re.compile(r"[\n\r]+|[。！？!?；;\\.]")


def _new_id() -> str:
    return str(uuid.uuid4())


def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = html.unescape(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x00", " ")
    return text


def _normalize_for_signature(text: str) -> str:
    return _normalize_text(text).strip()


def _normalize_for_lines(line: str) -> str:
    line = line.strip()
    if not line:
        return ""
    return _WS_RE.sub(" ", line)


def _short_key(text: str) -> str:
    text = _normalize_text(text).lower()
    text = _WS_RE.sub("", text)
    key = _SHORT_KEY_RE.sub("", text)
    if key:
        return key
    return f"__empty__{len(text) // 8}"


def _edit_sim(a: str, b: str) -> float:
    m = max(len(a), len(b))
    if m == 0:
        return 1.0
    d = int(Levenshtein.distance(a, b))
    return 1.0 - d / m


def _pow_u64(base: int, exp: int) -> np.uint64:
    mask = (1 << 64) - 1
    out = 1
    for _ in range(exp):
        out = (out * base) & mask
    return np.uint64(out)


def _poly_pows(n: int, base: int = 1315423911) -> np.ndarray:
    return np.array([_pow_u64(base, n - 1 - i) for i in range(n)], dtype=np.uint64)


def _mix64(x: np.ndarray) -> np.ndarray:
    x = (x ^ (x >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    x = (x ^ (x >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return x ^ (x >> np.uint64(31))


def _make_permutations(num_perm: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    a = rng.integers(0, 1 << 64, size=num_perm, dtype=np.uint64) | np.uint64(1)
    b = rng.integers(0, 1 << 64, size=num_perm, dtype=np.uint64)
    return a.astype(np.uint64, copy=False), b.astype(np.uint64, copy=False)


def _char_ngram_hashes(text: str, *, n: int, pows: np.ndarray) -> np.ndarray:
    t = _normalize_for_signature(text)
    if len(t) < n:
        return np.empty(0, dtype=np.uint64)
    codepoints = np.frombuffer(t.encode("utf-32le"), dtype=np.uint32).astype(
        np.uint64, copy=False
    )
    L = int(codepoints.shape[0])
    out_len = L - n + 1
    out = codepoints[:out_len] * pows[0]
    for i in range(1, n):
        out += codepoints[i : i + out_len] * pows[i]
    return out


def _minhash_signature_mixed(
    mixed_u64: np.ndarray, *, perm_a: np.ndarray, perm_b: np.ndarray
) -> np.ndarray | None:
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


def _clean_raw(text: str) -> str:
    return _normalize_for_signature(text)


def _clean_split(text: str) -> str:
    t = _normalize_text(text)
    kept: list[str] = []
    for raw in _TEMPLATE_SPLIT_RE.split(t):
        s = _normalize_for_lines(raw)
        if not s:
            continue
        kept.append(s)
    return "\n".join(kept).strip()


def _dedup_short_key(
    df: pd.DataFrame, *, edit_threshold: float, short_len: int
) -> pd.DataFrame:
    df = df.copy()
    df["content_len"] = df["content_clean"].astype(str).map(len).astype(int)
    mask = (df["content_len"] > 0) & (df["content_len"] < int(short_len))
    df["short_key"] = ""
    df.loc[mask, "short_key"] = df.loc[mask, "content_clean"].map(_short_key)

    to_drop: set[int] = set()
    for _, sub in df[mask].groupby("short_key", sort=False):
        if len(sub) <= 1:
            continue
        # Representative: longest, tie by earliest row order.
        rep_idx = sub.sort_values(
            ["content_len"], ascending=[False], kind="mergesort"
        ).index[0]
        rep_text = str(df.at[rep_idx, "content_clean"])
        rep_len = len(rep_text)
        for idx in sub.index:
            if idx == rep_idx:
                continue
            s = str(df.at[idx, "content_clean"])
            max_len = max(len(s), rep_len)
            if max_len == 0:
                continue
            # Length-diff guard (same as spec thresholding logic).
            max_dist = int(np.ceil((1.0 - float(edit_threshold)) * max_len))
            if abs(len(s) - rep_len) > max_dist:
                continue
            if _edit_sim(s, rep_text) >= float(edit_threshold):
                to_drop.add(int(idx))
    if not to_drop:
        return df
    return df.drop(index=sorted(to_drop)).reset_index(drop=True)


def _dedup_short_lsh(
    df: pd.DataFrame,
    *,
    edit_threshold: float,
    ngram_n: int,
    num_perm: int,
    band_size: int,
    min_band_votes: int,
    bucket_top_k: int,
    top_candidates: int,
    max_bucket_df: int | None,
    seed: int,
) -> pd.DataFrame:
    if df.empty:
        return df
    if int(num_perm) % int(band_size) != 0:
        raise ValueError("num_perm must be divisible by band_size")

    df = df.copy().reset_index(drop=True)
    texts = df["content_clean"].astype(str).tolist()
    lens = df["content_len"].astype(int).to_numpy()

    perm_a, perm_b = _make_permutations(int(num_perm), int(seed))
    pows = _poly_pows(int(ngram_n))
    num_bands = int(num_perm) // int(band_size)

    # Band keys per doc (skip invalid docs with too-short strings).
    rows_bk: list[tuple[int, int, int]] = []
    c1 = np.uint64(0x9E3779B97F4A7C15)
    for i, t in enumerate(texts):
        hashes = _char_ngram_hashes(t, n=int(ngram_n), pows=pows)
        if hashes.size == 0:
            continue
        mixed = _mix64(hashes.astype(np.uint64, copy=False))
        sig = _minhash_signature_mixed(mixed, perm_a=perm_a, perm_b=perm_b)
        if sig is None:
            continue
        sig_bytes = sig.byteswap().tobytes()
        for b in range(num_bands):
            start = b * int(band_size) * 8
            end = (b + 1) * int(band_size) * 8
            bh = np.uint64(xxhash.xxh64_intdigest(sig_bytes[start:end]))
            bk = bh ^ (np.uint64(b) * c1)
            rows_bk.append((int(bk), int(i), int(lens[i])))

    if not rows_bk:
        return df

    mem = pd.DataFrame(rows_bk, columns=["bucket_key", "doc", "doc_len"])

    # Bucket df and anchor selection.
    df_cnt = mem.groupby("bucket_key", sort=False)["doc"].count().rename("df")
    if max_bucket_df is not None:
        df_cnt = df_cnt[df_cnt <= int(max_bucket_df)]
    if df_cnt.empty:
        return df
    mem = mem.merge(df_cnt.reset_index(), on="bucket_key", how="inner")

    k = max(1, min(int(bucket_top_k), 8))

    # rep_min (doc with smallest id in the bucket)
    reps = (
        mem.groupby("bucket_key", sort=False)["doc"]
        .min()
        .reset_index()
        .rename(columns={"doc": "rep"})
    )

    # rep_long (longest doc in bucket, tie by smallest doc id)
    if k >= 2:
        rep_long = (
            mem.sort_values(
                ["bucket_key", "doc_len", "doc"],
                ascending=[True, False, True],
                kind="mergesort",
            )
            .drop_duplicates(subset=["bucket_key"], keep="first")[["bucket_key", "doc"]]
            .rename(columns={"doc": "rep"})
        )
        reps = pd.concat([reps, rep_long], ignore_index=True)

    # salted pseudo-random anchors
    hmod = 2147483648  # 2^31
    for i in range(max(0, k - 2)):
        salt = 1000003 * (i + 1)
        mem[f"_h{i}"] = (
            (mem["doc"].astype(np.int64) * 1103515245 + salt) % hmod
        ).astype(np.int64)
        rep_h = (
            mem.sort_values(
                ["bucket_key", f"_h{i}", "doc"],
                ascending=[True, True, True],
                kind="mergesort",
            )
            .drop_duplicates(subset=["bucket_key"], keep="first")[["bucket_key", "doc"]]
            .rename(columns={"doc": "rep"})
        )
        reps = pd.concat([reps, rep_h], ignore_index=True)

    reps = reps.drop_duplicates(subset=["bucket_key", "rep"], keep="first")

    # Candidate pairs: each doc in bucket votes for each anchor in the same bucket.
    cand = mem.merge(reps, on="bucket_key", how="inner")[["doc", "rep"]]
    cand = cand[cand["doc"] != cand["rep"]]
    if cand.empty:
        return df

    src = cand[["doc", "rep"]].max(axis=1)
    dst = cand[["doc", "rep"]].min(axis=1)
    votes = (
        pd.DataFrame({"src": src, "dst": dst})
        .groupby(["src", "dst"], sort=False)
        .size()
        .rename("votes")
        .reset_index()
    )
    votes = votes[votes["votes"] >= int(min_band_votes)]
    if votes.empty:
        return df

    # Verify top-N candidates per src and union if EditSim>=threshold.
    votes = votes.sort_values(
        ["src", "votes", "dst"], ascending=[True, False, True], kind="mergesort"
    )
    votes["rank"] = votes.groupby("src", sort=False).cumcount()
    votes = votes[votes["rank"] < int(top_candidates)]

    parent = np.full(len(df), -1, dtype=np.int32)
    # NO POINTER JUMPING. Just direct parent assignment.
    # But we want to avoid chaining A -> B -> C.
    # If we just use the verified pairs, we can build a graph and extract connected components,
    # OR we can just pick the parent with the smallest ID and NOT pointer jump.
    # If we don't pointer jump, A->B means A is dropped. B is kept (unless B->C).
    # If A->B and B->C, A and B are dropped, C is kept. This is fine IF A is similar to C.
    # But we don't know if A is similar to C!
    # Let's try skipping path compression to see if it fixes the F drop.
    for r in votes.itertuples(index=False):
        s = int(r.src)
        d = int(r.dst)
        a = texts[s]
        b = texts[d]
        max_len = max(len(a), len(b))
        if max_len == 0:
            continue
        max_dist = int(np.ceil((1.0 - float(edit_threshold)) * max_len))
        if abs(len(a) - len(b)) > max_dist:
            continue
        if _edit_sim(a, b) >= float(edit_threshold):
            cur = int(parent[s])
            if cur < 0 or d < cur:
                parent[s] = np.int32(d)

    # REMOVE PATH COMPRESSION
    # def find(x: int) -> int: ...

    roots = np.arange(len(df), dtype=np.int32)
    for i in range(len(df)):
        if parent[i] >= 0:
            roots[i] = int(parent[i])

    # Select representative per component (longest, tie by smaller id).
    best: dict[int, int] = {}
    for i, r in enumerate(roots.tolist()):
        cur = best.get(r)
        if (
            cur is None
            or int(lens[i]) > int(lens[cur])
            or (int(lens[i]) == int(lens[cur]) and i < cur)
        ):
            best[r] = i
    keep = set(best.values())
    return df.iloc[sorted(keep)].reset_index(drop=True)


@dataclass(frozen=True)
class AblationCfg:
    clean_mode: str = "raw"  # raw | split
    use_short_lsh: bool = True
    ngram_n: int = 3
    num_perm: int = 128
    band_size: int = 4
    min_band_votes: int = 2
    bucket_top_k: int = 4
    top_candidates: int = 40
    max_bucket_df: int = 200000  # <=0 disables df filter


def _generate_c_hard_dataset(
    pool: pd.DataFrame,
    *,
    seed: int,
    c_groups: int,
    f_docs: int,
    group_size_min: int = 2,
    group_size_max: int = 8,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    rng = random.Random(seed)

    # Pick base short texts.
    cand = pool[["content"]].copy()
    cand["content"] = cand["content"].astype(str)
    cand["norm"] = cand["content"].map(_normalize_for_signature)
    cand["len"] = cand["norm"].map(len)
    cand = cand[(cand["len"] >= 10) & (cand["len"] <= 180)]
    bases = cand["norm"].tolist()
    rng.shuffle(bases)

    used_keys: set[str] = set()
    rows: list[dict[str, str]] = []
    groups: dict[str, Any] = {"A": [], "B": [], "C": [], "D": [], "E": [], "F": []}

    def mutate(base: str, *, force_sub: bool) -> str:
        s = list(base)
        if not s:
            return base
        # pick edit budget small enough to stay >=0.8 for most lengths
        edits = 1 if len(s) < 20 else rng.randint(1, max(1, len(s) // 15))
        for _ in range(edits):
            op = rng.random()
            if force_sub or op < 0.55:
                # substitute one non-space char
                idxs = [i for i, ch in enumerate(s) if not ch.isspace()]
                if not idxs:
                    continue
                i = rng.choice(idxs)
                ch = s[i]
                if "a" <= ch <= "z":
                    s[i] = rng.choice("abcdefghijklmnopqrstuvwxyz")
                elif "A" <= ch <= "Z":
                    s[i] = rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                elif "0" <= ch <= "9":
                    s[i] = rng.choice("0123456789")
                else:
                    # generic unicode: tweak to a nearby codepoint (keeps script-ish)
                    s[i] = chr(max(0, ord(ch) + rng.choice([-2, -1, 1, 2])))
                force_sub = False
            elif op < 0.75:
                # insert / delete a space
                if rng.random() < 0.5 and len(s) < 190:
                    i = rng.randrange(0, len(s) + 1)
                    s.insert(i, " ")
                else:
                    idxs = [i for i, ch in enumerate(s) if ch.isspace()]
                    if idxs:
                        s.pop(rng.choice(idxs))
            else:
                # punctuation tweak at end
                if len(s) < 195:
                    s.append(rng.choice(["!", "！", ".", "。", "?", "？", ",", "，"]))
        return "".join(s)

    gi = 0
    bi = 0
    while gi < int(c_groups) and bi < len(bases):
        base = bases[bi]
        bi += 1
        if "\n" in base:
            continue
        k = _short_key(base)
        if not k or k in used_keys:
            continue
        used_keys.add(k)

        gsize = rng.randint(int(group_size_min), int(group_size_max))
        variants = [base]
        tries = 0
        while len(variants) < gsize and tries < gsize * 200:
            v = mutate(base, force_sub=(len(variants) == 1))
            v = _normalize_for_signature(v)
            if not v or v == base or v in variants:
                tries += 1
                continue
            if len(v) > 190:
                tries += 1
                continue
            if _edit_sim(base, v) < 0.80:
                tries += 1
                continue
            variants.append(v)
            tries += 1
        if len(variants) < gsize:
            continue

        doc_ids: list[str] = []
        for v in variants:
            did = _new_id()
            doc_ids.append(did)
            rows.append({"doc_id": did, "content": v})
        groups["C"].append({"group_id": f"C{gi}", "doc_ids": doc_ids})
        gi += 1

    # F: sample independent short docs from the pool (non-empty, not in C groups)
    used_contents = {r["content"] for r in rows}
    f_ids: list[str] = []
    for t in bases:
        if len(f_ids) >= int(f_docs):
            break
        if t in used_contents:
            continue
        did = _new_id()
        f_ids.append(did)
        rows.append({"doc_id": did, "content": t})
    groups["F"] = f_ids

    rng.shuffle(rows)
    df = pd.DataFrame(rows)
    truth: dict[str, Any] = {
        "version": 1,
        "seed": seed,
        "config": {"c_groups": int(c_groups), "f_docs": int(f_docs)},
        "groups": groups,
    }
    return df, truth


def _run_cfg(
    df_in: pd.DataFrame, truth: dict[str, Any], *, cfg: AblationCfg
) -> ScoreBreakdown:
    df = df_in[["doc_id", "content"]].copy()

    if cfg.clean_mode == "raw":
        df["content_clean"] = df["content"].astype(str).map(_clean_raw)
    elif cfg.clean_mode == "split":
        df["content_clean"] = df["content"].astype(str).map(_clean_split)
    else:
        raise ValueError(f"unknown clean_mode: {cfg.clean_mode}")

    df = df[df["content_clean"].astype(str).map(len) > 0].reset_index(drop=True)
    df["content_len"] = df["content_clean"].astype(str).map(len).astype(int)

    # Only short texts exist in this dataset.
    df = _dedup_short_key(df, edit_threshold=0.90, short_len=200)

    if cfg.use_short_lsh:
        max_bucket_df = None if int(cfg.max_bucket_df) <= 0 else int(cfg.max_bucket_df)
        df = _dedup_short_lsh(
            df,
            edit_threshold=0.90,
            ngram_n=int(cfg.ngram_n),
            num_perm=int(cfg.num_perm),
            band_size=int(cfg.band_size),
            min_band_votes=int(cfg.min_band_votes),
            bucket_top_k=int(cfg.bucket_top_k),
            top_candidates=int(cfg.top_candidates),
            max_bucket_df=max_bucket_df,
            seed=42,
        )

    out_rows = (
        df[["doc_id", "content_clean"]]
        .rename(columns={"content_clean": "content"})
        .to_dict("records")
    )
    return score_output(truth, out_rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="C-hard local ablation (short-text dedup)")
    ap.add_argument("--pool", default="Analysis/data_1g/part-0000.jsonl")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--c-groups", type=int, default=800)
    ap.add_argument("--f-docs", type=int, default=8000)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    pool_data = []
    with open(args.pool, "r") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                pool_data.append(json.loads(line))
            except:
                pass
    pool = pd.DataFrame(pool_data)
    df_in, truth = _generate_c_hard_dataset(
        pool,
        seed=int(args.seed),
        c_groups=int(args.c_groups),
        f_docs=int(args.f_docs),
    )

    cfgs = [
        ("raw_key_only", AblationCfg(clean_mode="raw", use_short_lsh=False)),
        (
            "raw_trigram",
            AblationCfg(
                clean_mode="raw", use_short_lsh=True, ngram_n=3, max_bucket_df=200000
            ),
        ),
        (
            "raw_bigram",
            AblationCfg(
                clean_mode="raw", use_short_lsh=True, ngram_n=2, max_bucket_df=200000
            ),
        ),
        (
            "split_trigram",
            AblationCfg(
                clean_mode="split", use_short_lsh=True, ngram_n=3, max_bucket_df=200000
            ),
        ),
        (
            "split_bigram",
            AblationCfg(
                clean_mode="split", use_short_lsh=True, ngram_n=2, max_bucket_df=200000
            ),
        ),
        (
            "split_bigram_nodf",
            AblationCfg(
                clean_mode="split", use_short_lsh=True, ngram_n=2, max_bucket_df=0
            ),
        ),
    ]

    rows = []
    for name, cfg in cfgs:
        b = _run_cfg(df_in, truth, cfg=cfg)
        row = {
            "name": name,
            "s_c": b.s_c,
            "s_f": b.s_f,
            "final": b.final_score,
            "details": b.details.get("C"),
        }
        rows.append(row)
        print(
            name,
            {
                "C": round(b.s_c, 4),
                "F": round(b.s_f, 4),
                "final": round(b.final_score, 2),
            },
            flush=True,
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps({"truth": truth, "rows": rows}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )
        print(f"written: {out_path}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

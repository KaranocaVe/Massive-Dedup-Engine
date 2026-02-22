from __future__ import annotations

import dataclasses
import html
import json
import random
import re
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import xxhash

from .spec_score import containment, edit_similarity, get_char_ngrams

try:
    import orjson as _orjson  # type: ignore
except Exception:  # pragma: no cover
    _orjson = None

SYNTH_VERSION = 11

_WS_RE = re.compile(r"\s+")
_SHORT_KEY_RE = re.compile(r"[^\w]+", flags=re.UNICODE)


def _new_id() -> str:
    return str(uuid.uuid4())


def _load_jsonl_docs(path: Path, *, limit: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                if _orjson is not None:
                    obj = _orjson.loads(line)
                else:
                    obj = json.loads(line, strict=False)
            except Exception:
                continue
            doc_id = obj.get("doc_id")
            content = obj.get("content")
            if isinstance(doc_id, str) and isinstance(content, str):
                out.append({"doc_id": doc_id, "content": content})
                if len(out) >= limit:
                    break
    return out


def sample_raw_pool(
    data_dir: Path,
    *,
    pool_size: int,
    seed: int,
    cache_path: Path | None = None,
    per_file_limit: int = 50_000,
) -> pd.DataFrame:
    """Sample a reusable pool of raw docs from local shards for synthetic generation."""
    if cache_path and cache_path.exists():
        return pd.read_parquet(cache_path)

    rng = random.Random(seed)
    files = sorted(data_dir.glob("part-*.jsonl"))
    if not files:
        raise FileNotFoundError(f"no shards found under {data_dir}")

    rng.shuffle(files)
    picked: list[dict[str, str]] = []
    for fp in files:
        need = pool_size - len(picked)
        if need <= 0:
            break
        docs = _load_jsonl_docs(fp, limit=min(per_file_limit, need))
        picked.extend(docs)

    df = pd.DataFrame(picked)
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache_path, index=False)
    return df


@dataclass(frozen=True)
class SynthConfig:
    # A/B/C/D counts are group counts.
    a_groups: int = 200
    b_groups: int = 20
    c_groups: int = 200
    d_groups: int = 200
    # E is number of hosts.
    e_hosts: int = 5000
    # F is number of independent docs.
    f_docs: int = 20000
    # Group sizes
    a_group_size: tuple[int, int] = (2, 5)
    b_group_size: tuple[int, int] = (50, 200)
    c_group_size: tuple[int, int] = (2, 8)
    d_children: tuple[int, int] = (2, 5)
    # Length filters for selecting bases
    long_min_len: int = 3000
    long_max_len: int = 50_000
    short_min_len: int = 5
    short_max_len: int = 180


_A_HEADERS = [
    "========== 导航栏 ==========\n首页 | 科技 | 财经 | 订阅我们\n",
    ">>> 网站顶部 <<<\n主页 - 新闻 - 专栏 - 会员中心\n",
    "[Header] Home | About | Contact | Privacy\n",
]
_A_FOOTERS = [
    "\n========== 页脚 ==========\n© 2024 ExampleSite. ICP备xxxxx号 | 关于我们 | 联系方式\n",
    "\n>>> 底部信息 <<<\nCopyright © 2024 Example. All rights reserved.\n",
    "\n[Footer] Terms | DMCA | Cookies\n",
]


def _wrap_with_template(core: str, rng: random.Random) -> str:
    return rng.choice(_A_HEADERS) + core + rng.choice(_A_FOOTERS)


def _jaccard_from_sets(s1: set[str], s2: set[str]) -> float:
    if not s1 and not s2:
        return 1.0
    if not s1 or not s2:
        return 0.0
    inter = len(s1 & s2)
    union = len(s1) + len(s2) - inter
    return inter / union if union > 0 else 0.0


def _perturb_text(text: str, rng: random.Random, rate: float = 0.002) -> str:
    if not text:
        return text
    chars = list(text)
    n = max(1, int(len(chars) * rate))
    for _ in range(n):
        i = rng.randrange(0, len(chars))
        if chars[i].isspace():
            chars[i] = " "
        else:
            chars[i] = rng.choice([" ", ".", ",", "!", "?", "-", "_"])
    return "".join(chars)


def _make_short_variants(base: str, rng: random.Random, k: int) -> list[str]:
    out = []
    for _ in range(k):
        s = base
        if rng.random() < 0.7:
            s = s + rng.choice(["!", "！", ".", "。", "?", "？"])
        if rng.random() < 0.5:
            s = s.replace(" ", "")
        if rng.random() < 0.5:
            s = s.replace(",", "，")
        if rng.random() < 0.3 and len(s) > 8:
            i = rng.randrange(0, len(s))
            s = s[:i] + rng.choice([" ", ""]) + s[i:]
        out.append(s)
    return out


def _pick_by_len(df: pd.DataFrame, *, min_len: int, max_len: int) -> pd.DataFrame:
    lens = df["content"].astype(str).map(len)
    return df[(lens >= min_len) & (lens <= max_len)]


def _short_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = html.unescape(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
    text = text.lower()
    text = _WS_RE.sub("", text)
    return _SHORT_KEY_RE.sub("", text)


def _ws_norm(text: str) -> str:
    """Whitespace-collapsed normalization used for cheap substring checks."""
    text = unicodedata.normalize("NFKC", text)
    text = html.unescape(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
    text = _WS_RE.sub(" ", text)
    return text.strip()


def generate_synth_dataset(
    pool: pd.DataFrame,
    *,
    seed: int,
    cfg: SynthConfig,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    rng = random.Random(seed)

    # Build a long-doc reservoir that is hard to accidentally merge outside of
    # the intended A/B/D/E constructions. In particular, we want:
    # - E hosts to not be near-duplicates of other docs (otherwise keeping host_id conflicts with dedup),
    # - F docs to be genuinely "independent" under the same representation the engine uses.
    #
    # We do this by running a *pool-level* near-dedup pass (MinHash LSH) on the raw pool,
    # then sampling bases from the deduped reservoir.
    try:
        from .local_engine import LocalConfig as _PoolCfg  # local import to keep module lightweight
        from .local_engine import lsh_dedup_prepared as _pool_lsh_dedup_prepared
        from .local_engine import _normalize_for_signature as _pool_norm_for_sig

        required_bases = cfg.a_groups + cfg.b_groups + cfg.d_groups + cfg.e_hosts + cfg.f_docs
        # Reservoir building is the expensive part. Use a large-enough subset of the pool to
        # find enough unique long docs without scanning the full pool.
        pool_sub = pool.sample(
            n=min(len(pool), max(100_000, required_bases * 4)),
            random_state=seed,
            replace=False,
        )
        # Reservoir config: build a long-doc pool that is *independent under the
        # official spec similarity* (char-5gram Jaccard >= 0.8).
        pool_cfg = _PoolCfg(
            seed=seed,
            # LSH settings: high recall, verified by signature similarity.
            num_perm=128,
            band_size=2,
            min_band_votes=1,
            lsh_sig_jaccard_min=0.8,
            lsh_exact_jaccard_min=0.0,
            lsh_sig_top_k=10,
            jobs=0,
        )

        # Build a raw long-doc dataframe for LSH dedup under the spec similarity.
        raw_df = pool_sub[["doc_id", "content"]].copy()
        raw_df["content_raw"] = raw_df["content"].map(lambda x: _pool_norm_for_sig(x) if isinstance(x, str) else "")
        raw_df["content_clean"] = raw_df["content_raw"]
        raw_df["content_len"] = raw_df["content_clean"].astype(str).map(len).astype(int)
        # exact duplicates removal
        raw_df["content_hash"] = raw_df["content_clean"].astype(str).map(
            lambda x: 0 if not x else xxhash.xxh64_intdigest(x.encode("utf-8"))
        )
        raw_df = raw_df.drop_duplicates(subset=["content_hash"], keep="first")

        raw_df = raw_df[
            (raw_df["content_len"] >= cfg.long_min_len)
            & (raw_df["content_len"] <= cfg.long_max_len)
        ].reset_index(drop=True)

        reservoir = _pool_lsh_dedup_prepared(raw_df, cfg=pool_cfg)
        long_pool = reservoir[["doc_id", "content_raw"]].rename(columns={"content_raw": "content"}).sample(
            frac=1.0, random_state=seed
        )
    except Exception:
        long_pool = _pick_by_len(pool, min_len=cfg.long_min_len, max_len=cfg.long_max_len).sample(
            frac=1.0, random_state=seed
        )
    short_pool = _pick_by_len(pool, min_len=cfg.short_min_len, max_len=cfg.short_max_len).sample(
        frac=1.0, random_state=seed + 1
    )

    long_texts = long_pool["content"].astype(str).tolist()
    short_texts = short_pool["content"].astype(str).tolist()
    if len(long_texts) < (cfg.a_groups + cfg.b_groups + cfg.d_groups + cfg.e_hosts + cfg.f_docs):
        raise RuntimeError("raw pool too small for requested synthetic config (long)")
    if len(short_texts) < cfg.c_groups:
        raise RuntimeError("raw pool too small for requested synthetic config (short)")

    rows: list[dict[str, str]] = []
    groups: dict[str, Any] = {"A": [], "B": [], "C": [], "D": [], "E": [], "F": []}

    used_long_idx = 0
    used_short_idx = 0
    used_short_keys: set[str] = set()

    def next_long() -> str:
        nonlocal used_long_idx
        if used_long_idx >= len(long_texts):
            raise RuntimeError("exhausted long_texts pool")
        t = long_texts[used_long_idx]
        used_long_idx += 1
        return t

    def next_short() -> str:
        nonlocal used_short_idx
        if used_short_idx >= len(short_texts):
            raise RuntimeError("exhausted short_texts pool")
        t = short_texts[used_short_idx]
        used_short_idx += 1
        return t

    # --- A ---
    gi = 0
    while gi < cfg.a_groups:
        core = next_long()
        gsize = rng.randint(*cfg.a_group_size)
        base = _perturb_text(_wrap_with_template(core, rng), rng, rate=0.001)
        base_grams = get_char_ngrams(base, n=5)
        variants = [base]
        tries = 0
        while len(variants) < gsize and tries < gsize * 40:
            v = _perturb_text(_wrap_with_template(core, rng), rng, rate=0.001)
            if _jaccard_from_sets(base_grams, get_char_ngrams(v, n=5)) >= 0.80:
                variants.append(v)
            tries += 1
        if len(variants) < gsize:
            continue
        doc_ids = []
        for v in variants:
            did = _new_id()
            doc_ids.append(did)
            rows.append({"doc_id": did, "content": v})
        groups["A"].append({"group_id": f"A{gi}", "doc_ids": doc_ids})
        gi += 1

    # --- B ---
    gi = 0
    while gi < cfg.b_groups:
        base = next_long()
        base_grams = get_char_ngrams(base, n=5)
        gsize = rng.randint(*cfg.b_group_size)
        doc_ids = []
        ok = True
        for j in range(gsize):
            if j == 0:
                v = base
            else:
                tries = 0
                v = _perturb_text(base, rng, rate=0.0015)
                sim = _jaccard_from_sets(base_grams, get_char_ngrams(v, n=5))
                while sim < 0.80 and tries < 20:
                    v = _perturb_text(base, rng, rate=0.0015)
                    sim = _jaccard_from_sets(base_grams, get_char_ngrams(v, n=5))
                    tries += 1
                if sim < 0.80:
                    ok = False
                    break
            did = _new_id()
            doc_ids.append(did)
            rows.append({"doc_id": did, "content": v})
        if not ok:
            # Retry with a different base document.
            continue
        groups["B"].append({"group_id": f"B{gi}", "doc_ids": doc_ids})
        gi += 1

    # --- D ---
    gi = 0
    while gi < cfg.d_groups:
        parent = next_long()
        n_children = rng.randint(*cfg.d_children)
        children_contents: list[str] = []
        for _ in range(n_children):
            L = len(parent)
            if L < 1000:
                continue
            start = rng.randint(0, max(0, L - 1000))
            end = min(L, start + rng.randint(max(400, L // 5), max(900, L // 2)))
            child = parent[start:end]
            if containment(child, parent, n=5) >= 0.90:
                children_contents.append(child)
        if not children_contents:
            continue
        parent_id = _new_id()
        rows.append({"doc_id": parent_id, "content": parent})
        child_ids = []
        for child in children_contents:
            cid = _new_id()
            child_ids.append(cid)
            rows.append({"doc_id": cid, "content": child})
        groups["D"].append({"group_id": f"D{gi}", "parent": parent_id, "children": child_ids})
        gi += 1

    # --- E ---
    fragments = [
        "【重要声明】本站所有内容仅供学习参考，不得用于商业用途。如有侵权请联系删除。",
        "转载请注明出处：www.example.com。使用本站内容即表示您同意遵守相关法律法规。",
    ]
    for i in range(cfg.e_hosts):
        base = next_long()
        host_id = _new_id()
        frag = fragments[i % len(fragments)]
        inject_at = rng.randint(0, max(0, len(base) - 1))
        injected = base[:inject_at] + "\n" + frag + "\n" + base[inject_at:]
        rows.append({"doc_id": host_id, "content": injected})
        groups["E"].append({"doc_id": host_id, "fragments": [frag]})

    # --- F ---
    for _ in range(cfg.f_docs):
        base = next_long()
        fid = _new_id()
        rows.append({"doc_id": fid, "content": base})
        groups["F"].append(fid)

    # --- C ---
    # Generate short-text groups last so we can avoid picking texts that are
    # (near-)contained in already-selected long documents.
    long_norms = [_ws_norm(r["content"]) for r in rows if len(r["content"]) >= 200]
    gi = 0
    while gi < cfg.c_groups:
        base = next_short()
        if "\n" in base:
            continue
        sk = _short_key(base)
        if not sk or sk in used_short_keys:
            continue
        base_norm = _ws_norm(base)
        if base_norm and any(base_norm in ln for ln in long_norms):
            continue

        gsize = rng.randint(*cfg.c_group_size)
        variants = [base]
        tries = 0
        while len(variants) < gsize and tries < gsize * 80:
            v = _make_short_variants(base, rng, 1)[0]
            if edit_similarity(base, v) >= 0.80:
                variants.append(v)
            tries += 1
        if len(variants) < gsize:
            continue
        used_short_keys.add(sk)
        doc_ids = []
        for v in variants:
            did = _new_id()
            doc_ids.append(did)
            rows.append({"doc_id": did, "content": v})
        groups["C"].append({"group_id": f"C{gi}", "doc_ids": doc_ids})
        gi += 1

    rng.shuffle(rows)
    df = pd.DataFrame(rows)
    truth: dict[str, Any] = {
        "version": SYNTH_VERSION,
        "seed": seed,
        "config": dataclasses.asdict(cfg),
        "groups": groups,
    }
    return df, truth

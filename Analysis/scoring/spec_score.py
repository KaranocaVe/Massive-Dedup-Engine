from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

try:
    from rapidfuzz.distance import Levenshtein as _rf_levenshtein  # type: ignore
except Exception:  # pragma: no cover
    _rf_levenshtein = None


def get_char_ngrams(text: str, n: int = 5) -> set[str]:
    """Spec-exact character n-gram set (n=5 by default)."""
    if len(text) < n:
        return {text} if text else set()
    return {text[i : i + n] for i in range(len(text) - n + 1)}


def jaccard_similarity(text1: str, text2: str, n: int = 5) -> float:
    s1 = get_char_ngrams(text1, n)
    s2 = get_char_ngrams(text2, n)
    if not s1 and not s2:
        return 1.0
    if not s1 or not s2:
        return 0.0
    return len(s1 & s2) / len(s1 | s2)


def containment(child: str, parent: str, n: int = 5) -> float:
    s_child = get_char_ngrams(child, n)
    s_parent = get_char_ngrams(parent, n)
    if not s_child:
        return 1.0
    return len(s_child & s_parent) / len(s_child)


def levenshtein_distance(a: str, b: str) -> int:
    if _rf_levenshtein is None:  # pragma: no cover
        raise RuntimeError("rapidfuzz is required for edit-distance scoring")
    return int(_rf_levenshtein.distance(a, b))


def edit_similarity(a: str, b: str) -> float:
    max_len = max(len(a), len(b))
    if max_len == 0:
        return 1.0
    return 1.0 - levenshtein_distance(a, b) / max_len


@dataclass(frozen=True)
class ScoreBreakdown:
    s_a: float
    s_b: float
    s_c: float
    s_d: float
    s_e: float
    s_f: float
    final_score: float
    details: dict[str, Any]


def _score_group_delete(groups: list[dict[str, Any]], kept: set[str]) -> tuple[float, dict[str, Any]]:
    deletable = 0
    deleted_correct = 0
    all_deleted_groups = 0
    for g in groups:
        doc_ids = list(g["doc_ids"])
        if len(doc_ids) <= 1:
            continue
        k = sum(1 for d in doc_ids if d in kept)
        deletable += len(doc_ids) - 1
        if k == 0:
            all_deleted_groups += 1
            continue
        deleted_correct += len(doc_ids) - k
    score = (deleted_correct / deletable) if deletable else 1.0
    return score, {"deletable": deletable, "deleted_correct": deleted_correct, "all_deleted_groups": all_deleted_groups}


def _score_containment(groups: list[dict[str, Any]], kept: set[str]) -> tuple[float, dict[str, Any]]:
    deletable = 0
    deleted_correct = 0
    parent_missing = 0
    for g in groups:
        parent = g["parent"]
        children = list(g["children"])
        if not children:
            continue
        deletable += len(children)
        if parent not in kept:
            parent_missing += 1
            continue
        deleted_correct += sum(1 for c in children if c not in kept)
    score = (deleted_correct / deletable) if deletable else 1.0
    return score, {"deletable": deletable, "deleted_correct": deleted_correct, "parent_missing_groups": parent_missing}


def _score_templates(cases: list[dict[str, Any]], output: dict[str, str]) -> tuple[float, dict[str, Any]]:
    hosts_total = len(cases)
    if hosts_total == 0:
        return 1.0, {"hosts_total": 0}

    hosts_kept = 0
    fragments_total = 0
    fragments_removed = 0
    missing_hosts = 0
    for c in cases:
        host = c["doc_id"]
        frags = list(c.get("fragments", []))
        fragments_total += len(frags)
        out_text = output.get(host)
        if out_text is None:
            missing_hosts += 1
            continue
        hosts_kept += 1
        for frag in frags:
            if frag not in out_text:
                fragments_removed += 1

    keep_ratio = hosts_kept / hosts_total
    clean_ratio = (fragments_removed / fragments_total) if fragments_total else 1.0
    # Spec text says "宿主保留得1分，片段移除得1分" -> average the two.
    score = 0.5 * keep_ratio + 0.5 * clean_ratio
    return score, {
        "hosts_total": hosts_total,
        "hosts_kept": hosts_kept,
        "missing_hosts": missing_hosts,
        "fragments_total": fragments_total,
        "fragments_removed": fragments_removed,
        "keep_ratio": keep_ratio,
        "clean_ratio": clean_ratio,
    }


def score_output(truth: dict[str, Any], output_rows: list[dict[str, str]]) -> ScoreBreakdown:
    output: dict[str, str] = {r["doc_id"]: r.get("content", "") for r in output_rows}
    kept = set(output.keys())

    groups = truth["groups"]
    s_a, d_a = _score_group_delete(groups.get("A", []), kept)
    s_b, d_b = _score_group_delete(groups.get("B", []), kept)
    s_c, d_c = _score_group_delete(groups.get("C", []), kept)
    s_d, d_d = _score_containment(groups.get("D", []), kept)
    s_e, d_e = _score_templates(groups.get("E", []), output)

    f_ids = set(groups.get("F", []))
    s_f = (sum(1 for d in f_ids if d in kept) / len(f_ids)) if f_ids else 1.0

    details = {"A": d_a, "B": d_b, "C": d_c, "D": d_d, "E": d_e, "F": {"total": len(f_ids), "kept": int(s_f * len(f_ids))}}

    if s_f < 0.90:
        final = 0.0
    else:
        final = 100.0 * (0.25 * s_a + 0.15 * s_b + 0.20 * s_c + 0.20 * s_d + 0.20 * s_e)

    return ScoreBreakdown(
        s_a=s_a,
        s_b=s_b,
        s_c=s_c,
        s_d=s_d,
        s_e=s_e,
        s_f=s_f,
        final_score=final,
        details=details,
    )


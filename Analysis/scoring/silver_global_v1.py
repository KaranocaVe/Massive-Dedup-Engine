from __future__ import annotations

"""Global (cross-shard) silver standard builder.

This module builds a large, **local** silver standard from the raw `./data/` shards.
It is intended for offline calibration / regression checks, not the official hidden
scoring set.

Pipeline (subcommands):
  1) precompute: for each shard, run `prepare_df` then compute LSH band keys for long docs.
     Writes:
       - meta/part-xxxx.parquet: gid, doc_id, content_len, content_hash, short_key, is_long, simhash
       - keys/part-xxxx.parquet: band_key, gid   (one row per (doc, band))
  2) build-edges: DuckDB aggregation over keys/* to produce (gid, rep, votes) candidate edges.
  3) build-hash-edges: exact-duplicate edges on cleaned `content_hash`.
  4) union: union-find over edges to pick a representative per component
     (max content_len, tie -> min gid).
  5) write-kept: write per-shard kept doc_ids using the UF root selection.

Notes:
  - `gid` is a 32-bit global id: (shard_id << 20) | local_row.
  - Each shard is expected to have < 2^20 prepared rows (the dataset here is ~200k/shard).
"""

import argparse
import dataclasses
import gc
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import local_engine as le
from .local_engine import LocalConfig, prepare_df
from .mp_utils import make_nondaemon_pool

try:
    import duckdb  # type: ignore
except Exception:  # pragma: no cover
    duckdb = None

try:
    import numba as _nb  # type: ignore
except Exception:  # pragma: no cover
    _nb = None

try:
    import orjson as _orjson  # type: ignore
except Exception:  # pragma: no cover
    _orjson = None


def _load_jsonl_docs(path: Path, *, limit: int) -> pd.DataFrame:
    doc_ids: list[str] = []
    contents: list[str] = []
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
                doc_ids.append(doc_id)
                contents.append(content)
                if limit and len(doc_ids) >= limit:
                    break
    return pd.DataFrame({"doc_id": doc_ids, "content": contents})


def _load_cfg(path: Path, key: str) -> LocalConfig:
    raw = json.loads(path.read_text("utf-8"))
    if key not in raw:
        raise KeyError(f"config key not found: {key!r} (available: {sorted(raw.keys())})")
    cfg_raw = dict(raw[key])
    field_names = {f.name for f in dataclasses.fields(LocalConfig)}
    params = {k: v for k, v in cfg_raw.items() if k in field_names}
    return LocalConfig(**params)


def _parse_shard_id(fp: Path) -> int:
    stem = fp.stem  # part-0001
    if stem.startswith("part-"):
        stem = stem[len("part-") :]
    try:
        return int(stem)
    except Exception as e:  # pragma: no cover
        raise ValueError(f"cannot parse shard id from filename: {fp}") from e


def _compute_lsh_keys_long(
    contents: list[str],
    lens: np.ndarray,
    *,
    cfg: LocalConfig,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Compute LSH band keys for *long* docs only (lens >= cfg.short_len)."""

    if int(cfg.num_perm) % int(cfg.band_size) != 0:
        raise ValueError("num_perm must be divisible by band_size")

    n_docs = int(len(contents))
    if n_docs != int(lens.shape[0]):
        raise ValueError("contents and lens length mismatch")

    num_bands = int(cfg.num_perm) // int(cfg.band_size)
    use_simhash = int(cfg.lsh_simhash_max_hd) > 0

    if n_docs == 0:
        return (
            np.empty((0, num_bands), dtype=np.uint64),
            np.empty((0,), dtype=np.bool_),
            None,
        )

    cpu = os.cpu_count() or 1
    jobs = int(cfg.jobs)
    if jobs <= 0:
        jobs = cpu
    jobs = max(1, min(jobs, cpu))

    shm_valid = shm_keys = shm_sigs = shm_simhash = None
    try:
        if jobs == 1 or n_docs < 2000:
            import xxhash

            perm_a, perm_b = le._make_permutations(int(cfg.num_perm), int(cfg.seed))
            pows5 = le._poly_pows(5)
            band_size = int(cfg.band_size)
            text_type = np.uint64(1)

            keys = np.zeros((n_docs, num_bands), dtype=np.uint64)
            valid = np.ones((n_docs,), dtype=np.bool_)
            simhashes = np.zeros((n_docs,), dtype=np.uint64) if use_simhash else None

            for i, text in enumerate(contents):
                if not text:
                    valid[i] = False
                    continue
                hashes = le._char_ngram_hashes(text, n=5, pows=pows5, max_chars=int(cfg.max_chars))
                if hashes.size == 0:
                    valid[i] = False
                    continue
                mixed = le._mix64(hashes.astype(np.uint64, copy=False))
                if simhashes is not None:
                    simhashes[i] = le._simhash64_from_mixed(
                        mixed,
                        sample_bits=int(cfg.lsh_simhash_sample_bits),
                        max_samples=int(cfg.lsh_simhash_max_samples),
                    )
                sig = le._minhash_signature_mixed(mixed, perm_a=perm_a, perm_b=perm_b)
                if sig is None:
                    valid[i] = False
                    continue
                sig_bytes = sig.byteswap().tobytes()
                with np.errstate(over="ignore"):
                    for b in range(num_bands):
                        start = b * band_size * 8
                        end = (b + 1) * band_size * 8
                        bh = xxhash.xxh64_intdigest(sig_bytes[start:end])
                        keys[i, b] = np.uint64(bh) ^ (np.uint64(b) * le._G_LSH_C1) ^ (
                            text_type * le._G_LSH_C2
                        )

            return keys, valid, simhashes

        # Parallel path: reuse local_engine's shared-memory LSH worker (fork-based).
        from multiprocessing.shared_memory import SharedMemory
        import multiprocessing as mp

        n_docs = int(n_docs)
        perm_a, perm_b = le._make_permutations(int(cfg.num_perm), int(cfg.seed))
        pows3 = le._poly_pows(3)
        pows5 = le._poly_pows(5)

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
        sigs.fill(np.uint64(0xFFFFFFFFFFFFFFFF))
        if simhashes is not None:
            simhashes.fill(np.uint64(0))

        # Copy-on-write globals for worker processes.
        le._G_LSH_CONTENTS = contents
        le._G_LSH_LENS = lens.astype(np.int64, copy=False)
        le._G_LSH_CFG = cfg
        le._G_LSH_PERM_A = perm_a
        le._G_LSH_PERM_B = perm_b
        le._G_LSH_POWS3 = pows3
        le._G_LSH_POWS5 = pows5
        le._G_LSH_NUM_BANDS = int(num_bands)

        chunk = max(256, n_docs // (jobs * 4))
        slices = [(i, min(n_docs, i + chunk)) for i in range(0, n_docs, chunk)]

        ctx = mp.get_context("fork")
        with ctx.Pool(
            processes=int(jobs),
            initializer=le._lsh_worker_attach,
            initargs=(
                shm_valid.name,
                shm_keys.name,
                shm_sigs.name,
                shm_simhash.name if shm_simhash is not None else None,
                n_docs,
                int(num_bands),
                int(cfg.num_perm),
                bool(use_simhash),
            ),
        ) as pool:
            for _ in pool.imap_unordered(le._lsh_worker_process, slices, chunksize=1):
                pass

        keys_out = keys.copy()
        valid_out = valid.copy()
        simhash_out = simhashes.copy() if simhashes is not None else None
        return keys_out, valid_out, simhash_out
    finally:
        # Detach/unlink shared memory segments.
        for shm in (shm_valid, shm_keys, shm_sigs, shm_simhash):
            if shm is None:
                continue
            try:
                shm.close()
            except Exception:
                pass
            try:
                shm.unlink()
            except Exception:
                pass
        # Drop fork-shared globals.
        le._G_LSH_CONTENTS = None
        le._G_LSH_LENS = None
        le._G_LSH_CFG = None
        le._G_LSH_PERM_A = None
        le._G_LSH_PERM_B = None
        le._G_LSH_POWS3 = None
        le._G_LSH_POWS5 = None
        le._G_LSH_NUM_BANDS = 0


def _precompute_one(
    args_tuple: tuple[str, str, str, str, int, int, int, bool],
) -> dict[str, Any]:
    shard_path, out_dir, cfg_json, cfg_key, limit, seed, jobs, overwrite = args_tuple
    fp = Path(shard_path)
    shard_id = _parse_shard_id(fp)
    stem = fp.stem

    out_root = Path(out_dir)
    meta_path = out_root / "meta" / f"{stem}.parquet"
    keys_path = out_root / "keys" / f"{stem}.parquet"
    stats_path = out_root / "stats" / f"{stem}.json"

    if meta_path.exists() and keys_path.exists() and stats_path.exists() and not overwrite:
        return {"shard": stem, "skipped": True}

    t0 = time.time()
    print(f"[{stem}] load...", flush=True)
    df_in = _load_jsonl_docs(fp, limit=int(limit))
    n_in = int(len(df_in))
    t_load = time.time()

    cfg = _load_cfg(Path(cfg_json), key=str(cfg_key))
    cfg = dataclasses.replace(cfg, seed=int(seed), jobs=int(jobs))

    print(f"[{stem}] prepare... rows={n_in}", flush=True)
    prepared = prepare_df(df_in, cfg=cfg).reset_index(drop=True)
    n_prepared = int(len(prepared))
    if n_prepared >= (1 << 20):
        raise ValueError(f"shard too large for gid encoding: {stem} n_prepared={n_prepared}")
    t_prep = time.time()

    # gid = (shard_id << 20) | local_row
    local_row = np.arange(n_prepared, dtype=np.uint32)
    gid = (np.uint32(shard_id) << np.uint32(20)) | local_row

    short_len = int(cfg.short_len)
    content_len = prepared["content_len"].astype(np.int32, copy=False).to_numpy()
    is_long = content_len >= np.int32(short_len)

    # Compute long-doc LSH keys (+ optional simhash).
    long_df = prepared[is_long].reset_index(drop=True)
    long_gid = gid[is_long]
    print(f"[{stem}] keys... long={int(long_df.shape[0])}", flush=True)

    keys = np.empty((0, int(cfg.num_perm) // int(cfg.band_size)), dtype=np.uint64)
    valid = np.empty((0,), dtype=np.bool_)
    simhash_vals: np.ndarray | None = None
    if int(long_df.shape[0]):
        long_contents = long_df["content_clean"].astype(str).tolist()
        long_lens = long_df["content_len"].astype(np.int64, copy=False).to_numpy()
        keys, valid, simhash_vals = _compute_lsh_keys_long(long_contents, long_lens, cfg=cfg)
        del long_contents
        del long_lens
        gc.collect()

    t_keys = time.time()

    # Write meta parquet (doc-level table).
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_df = pd.DataFrame(
        {
            "gid": gid.astype(np.uint32, copy=False),
            "doc_id": prepared["doc_id"].astype(str),
            "content_len": content_len.astype(np.int32, copy=False),
            "content_hash": prepared["content_hash"].astype("uint64", copy=False),
            "short_key": prepared["short_key"],
            "is_long": is_long.astype(bool, copy=False),
        }
    )
    simhash_full = np.zeros((n_prepared,), dtype=np.uint64)
    if simhash_vals is not None and int(simhash_vals.shape[0]) == int(long_gid.shape[0]):
        simhash_full[is_long] = simhash_vals.astype(np.uint64, copy=False)
    meta_df["simhash"] = simhash_full
    meta_df.to_parquet(meta_path, index=False)

    # Write keys parquet (band_key,gid) for long docs only.
    keys_path.parent.mkdir(parents=True, exist_ok=True)
    if int(keys.shape[0]):
        if bool(valid.size) and not bool(valid.all()):
            keys = keys[valid]
            long_gid = long_gid[valid]

        num_bands = int(keys.shape[1])
        flat_key = keys.reshape(-1).astype(np.uint64, copy=False)
        flat_gid = np.repeat(long_gid.astype(np.uint32, copy=False), num_bands)

        import pyarrow as pa
        import pyarrow.parquet as pq

        table = pa.table(
            {
                "band_key": pa.array(flat_key, type=pa.uint64()),
                "gid": pa.array(flat_gid, type=pa.uint32()),
            }
        )
        pq.write_table(table, keys_path, compression="zstd")
    else:
        pd.DataFrame(
            {"band_key": pd.Series([], dtype="uint64"), "gid": pd.Series([], dtype="uint32")}
        ).to_parquet(keys_path, index=False)

    t_write = time.time()

    del prepared
    del df_in
    gc.collect()

    stats = {
        "shard": stem,
        "path": str(fp),
        "cfg_key": str(cfg_key),
        "seed": int(seed),
        "jobs": int(jobs),
        "limit": int(limit),
        "n_in": n_in,
        "n_prepared": n_prepared,
        "n_long": int(is_long.sum()),
        "n_key_rows": int(keys.shape[0]) * int(keys.shape[1]) if int(keys.size) else 0,
        "seconds": float(t_write - t0),
        "seconds_load": float(t_load - t0),
        "seconds_prepare": float(t_prep - t_load),
        "seconds_keys": float(t_keys - t_prep),
        "seconds_write": float(t_write - t_keys),
    }
    stats_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    print(f"[{stem}] done prepared={n_prepared} long={int(is_long.sum())} ({stats['seconds']:.1f}s)", flush=True)
    return stats


def cmd_precompute(args: argparse.Namespace) -> None:
    data_dir = Path(args.data_dir)
    files = sorted(data_dir.glob(args.glob))
    if not files:
        raise FileNotFoundError(f"no shards found under {data_dir} with glob={args.glob!r}")

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    cpu = os.cpu_count() or 1
    workers = int(args.workers)
    if workers <= 0:
        workers = 1
    workers = max(1, min(workers, cpu))

    jobs = int(args.jobs)
    if jobs <= 0:
        jobs = max(1, cpu // workers) if workers > 1 else cpu
    else:
        jobs = max(1, min(jobs, cpu))

    tasks = [
        (
            str(fp),
            str(out_root),
            str(args.config_json),
            str(args.key),
            int(args.limit_per_file),
            int(args.seed),
            int(jobs),
            bool(args.overwrite),
        )
        for fp in files
    ]

    t0 = time.time()
    if workers == 1:
        for t in tasks:
            _precompute_one(t)
    else:
        with make_nondaemon_pool(processes=workers) as pool:
            for _ in pool.imap_unordered(_precompute_one, tasks, chunksize=1):
                pass

    print(f"[done] precompute out={out_root} shards={len(files)} ({time.time()-t0:.1f}s)", flush=True)


def cmd_build_edges(args: argparse.Namespace) -> None:
    if duckdb is None:  # pragma: no cover
        raise RuntimeError("duckdb is required for build-edges")

    out_root = Path(args.out_dir)
    keys_glob = str(out_root / "keys" / "part-*.parquet")
    out_path = out_root / "edges" / "lsh_candidates.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    min_votes = int(args.min_votes)
    top_k = int(args.top_k)
    if min_votes <= 0:
        raise ValueError("--min-votes must be positive")
    if top_k <= 0:
        raise ValueError("--top-k must be positive")

    con = duckdb.connect(database=str(out_root / "duckdb_edges.duckdb"))
    try:
        con.execute(f"PRAGMA threads={int(args.threads)}")
        con.execute(f"PRAGMA memory_limit='{args.memory_limit}'")
        con.execute("PRAGMA enable_progress_bar")

        sql = f"""
WITH keys AS (
  SELECT CAST(band_key AS BIGINT) AS band_key, CAST(gid AS BIGINT) AS gid
  FROM read_parquet('{keys_glob}')
),
reps AS (
  SELECT band_key, MIN(gid) AS rep
  FROM keys
  GROUP BY band_key
  HAVING COUNT(*) > 1
),
pairs AS (
  SELECT k.gid AS gid, r.rep AS rep
  FROM keys k
  JOIN reps r USING (band_key)
  WHERE k.gid != r.rep
),
votes AS (
  SELECT gid, rep, COUNT(*) AS votes
  FROM pairs
  GROUP BY gid, rep
  HAVING COUNT(*) >= {min_votes}
),
ranked AS (
  SELECT gid, rep, votes,
         ROW_NUMBER() OVER (PARTITION BY gid ORDER BY votes DESC, rep ASC) AS rn
  FROM votes
)
SELECT gid, rep, votes
FROM ranked
WHERE rn <= {top_k}
"""
        con.execute(f"COPY ({sql}) TO '{out_path}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        print(f"written: {out_path}", flush=True)
    finally:
        con.close()


def cmd_build_hash_edges(args: argparse.Namespace) -> None:
    if duckdb is None:  # pragma: no cover
        raise RuntimeError("duckdb is required for build-hash-edges")

    out_root = Path(args.out_dir)
    meta_glob = str(out_root / "meta" / "part-*.parquet")
    out_path = out_root / "edges" / "hash_edges.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(database=str(out_root / "duckdb_edges.duckdb"))
    try:
        con.execute(f"PRAGMA threads={int(args.threads)}")
        con.execute(f"PRAGMA memory_limit='{args.memory_limit}'")
        con.execute("PRAGMA enable_progress_bar")

        sql = f"""
WITH meta AS (
  SELECT CAST(gid AS BIGINT) AS gid, CAST(content_hash AS BIGINT) AS h, CAST(content_len AS INTEGER) AS clen
  FROM read_parquet('{meta_glob}')
  WHERE content_len > 0
),
reps AS (
  SELECT h, MIN(gid) AS rep
  FROM meta
  GROUP BY h
  HAVING COUNT(*) > 1
)
SELECT m.gid AS gid, r.rep AS rep
FROM meta m
JOIN reps r USING (h)
WHERE m.gid != r.rep
"""
        con.execute(f"COPY ({sql}) TO '{out_path}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        print(f"written: {out_path}", flush=True)
    finally:
        con.close()


if _nb is not None:

    @_nb.njit(cache=True)
    def _uf_find(parent: np.ndarray, x: int) -> int:
        while True:
            p = int(parent[x])
            if p == x:
                return x
            gp = int(parent[p])
            parent[x] = np.int32(gp)
            x = gp

    @_nb.njit(cache=True)
    def _uf_union_best(parent: np.ndarray, lens: np.ndarray, a: int, b: int) -> None:
        ra = _uf_find(parent, a)
        rb = _uf_find(parent, b)
        if ra == rb:
            return
        la = int(lens[ra])
        lb = int(lens[rb])
        # root = max(len), tie -> min gid
        if la > lb or (la == lb and ra < rb):
            parent[rb] = np.int32(ra)
        else:
            parent[ra] = np.int32(rb)

    @_nb.njit(cache=True)
    def _uf_union_edges(parent: np.ndarray, lens: np.ndarray, a: np.ndarray, b: np.ndarray) -> None:
        for i in range(a.shape[0]):
            _uf_union_best(parent, lens, int(a[i]), int(b[i]))


def _read_parquet_batches(path: Path, columns: list[str], *, batch_rows: int) -> Any:
    import pyarrow.dataset as ds

    dataset = ds.dataset(str(path), format="parquet")
    scanner = dataset.scan(columns=columns, batch_size=int(batch_rows))
    for batch in scanner.to_batches():
        yield batch


def cmd_union(args: argparse.Namespace) -> None:
    if _nb is None:  # pragma: no cover
        raise RuntimeError("numba is required for union")

    out_root = Path(args.out_dir)
    meta_dir = out_root / "meta"
    lsh_edges = out_root / "edges" / "lsh_candidates.parquet"
    hash_edges = out_root / "edges" / "hash_edges.parquet"

    if not meta_dir.exists():
        raise FileNotFoundError(f"missing meta dir: {meta_dir}")
    if not lsh_edges.exists():
        raise FileNotFoundError(f"missing LSH edges: {lsh_edges}")
    if args.with_hash_edges and not hash_edges.exists():
        raise FileNotFoundError(f"missing hash edges: {hash_edges}")

    max_shard = int(args.max_shard_id)
    n = (max_shard + 1) * (1 << 20)

    uf_dir = out_root / "uf"
    uf_dir.mkdir(parents=True, exist_ok=True)
    parent_path = uf_dir / "parent.int32"
    lens_path = uf_dir / "lens.int32"
    done_lens = uf_dir / "lens.done"
    done_lsh = uf_dir / "edges_lsh.done"
    done_hash = uf_dir / "edges_hash.done"

    if bool(args.resume) and parent_path.exists() and lens_path.exists():
        parent = np.memmap(parent_path, dtype=np.int32, mode="r+", shape=(n,))
        lens = np.memmap(lens_path, dtype=np.int32, mode="r+", shape=(n,))
    else:
        parent = np.memmap(parent_path, dtype=np.int32, mode="w+", shape=(n,))
        lens = np.memmap(lens_path, dtype=np.int32, mode="w+", shape=(n,))
        parent[:] = np.arange(n, dtype=np.int32)
        lens[:] = np.int32(0)

    if not (bool(args.resume) and done_lens.exists()):
        import pyarrow.dataset as ds

        dataset = ds.dataset(str(meta_dir), format="parquet")
        scanner = dataset.scan(columns=["gid", "content_len"], batch_size=int(args.batch_rows))
        filled = 0
        for batch in scanner.to_batches():
            gids = batch.column(0).to_numpy(zero_copy_only=False).astype(np.int64, copy=False)
            clens = batch.column(1).to_numpy(zero_copy_only=False).astype(np.int32, copy=False)
            lens[gids] = clens
            filled += int(gids.shape[0])
            if filled and (filled % int(args.log_every) == 0):
                print(f"[lens] filled={filled}", flush=True)

        done_lens.write_text("ok", encoding="utf-8")

    def _apply_edges(edge_path: Path, *, label: str) -> None:
        total = 0
        t0 = time.time()
        for batch in _read_parquet_batches(edge_path, ["gid", "rep"], batch_rows=int(args.batch_rows)):
            a = batch.column(0).to_numpy(zero_copy_only=False).astype(np.int64, copy=False)
            b = batch.column(1).to_numpy(zero_copy_only=False).astype(np.int64, copy=False)
            _uf_union_edges(parent, lens, a, b)
            total += int(a.shape[0])
            if total and (total % int(args.log_every) == 0):
                print(f"[{label}] edges={total} ({time.time()-t0:.1f}s)", flush=True)
        print(f"[{label}] done edges={total} ({time.time()-t0:.1f}s)", flush=True)

    if not (bool(args.resume) and done_lsh.exists()):
        _apply_edges(lsh_edges, label="lsh")
        done_lsh.write_text("ok", encoding="utf-8")

    if bool(args.with_hash_edges) and not (bool(args.resume) and done_hash.exists()):
        _apply_edges(hash_edges, label="hash")
        done_hash.write_text("ok", encoding="utf-8")

    parent.flush()
    lens.flush()
    print(f"[done] union out={out_root} n={n}", flush=True)


def cmd_write_kept(args: argparse.Namespace) -> None:
    out_root = Path(args.out_dir)
    meta_dir = out_root / "meta"
    uf_dir = out_root / "uf"
    kept_dir = out_root / "kept"
    kept_dir.mkdir(parents=True, exist_ok=True)

    max_shard = int(args.max_shard_id)
    n = (max_shard + 1) * (1 << 20)

    parent_path = uf_dir / "parent.int32"
    lens_path = uf_dir / "lens.int32"
    if not parent_path.exists() or not lens_path.exists():
        raise FileNotFoundError(f"missing union-find arrays under: {uf_dir}")

    parent = np.memmap(parent_path, dtype=np.int32, mode="r", shape=(n,))
    lens = np.memmap(lens_path, dtype=np.int32, mode="r", shape=(n,))

    files = sorted(meta_dir.glob("part-*.parquet"))
    if not files:
        raise FileNotFoundError(f"no meta shards under: {meta_dir}")

    import pyarrow as pa
    import pyarrow.parquet as pq

    total_kept = 0
    total_rows = 0
    t0 = time.time()

    for fp in files:
        stem = fp.stem
        out_path = kept_dir / f"{stem}.parquet"
        if out_path.exists() and not bool(args.overwrite):
            if bool(args.verbose):
                print(f"[{stem}] skip (exists)", flush=True)
            continue

        meta = pd.read_parquet(fp, columns=["gid", "doc_id"])
        gids = meta["gid"].to_numpy(dtype=np.int64, copy=False)
        total_rows += int(gids.shape[0])

        is_present = lens[gids] >= np.int32(0)  # always True for present rows, but keeps typing explicit
        is_root = parent[gids] == gids.astype(np.int32, copy=False)
        keep_mask = is_present & is_root

        kept_ids = meta.loc[keep_mask, "doc_id"].astype(str).tolist()
        total_kept += int(len(kept_ids))

        table = pa.table({"doc_id": pa.array(kept_ids, type=pa.string())})
        pq.write_table(table, out_path, compression="zstd")
        if bool(args.verbose):
            print(f"[{stem}] kept={len(kept_ids)} written={out_path}", flush=True)

    summary = {
        "meta_shards": int(len(files)),
        "total_meta_rows": int(total_rows),
        "total_kept": int(total_kept),
        "seconds": float(time.time() - t0),
    }
    (out_root / "kept_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[done] write-kept out={kept_dir} kept={total_kept} ({summary['seconds']:.1f}s)", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(required=True)

    ap_p = sub.add_parser("precompute")
    ap_p.add_argument("--data-dir", default="data")
    ap_p.add_argument("--glob", default="part-*.jsonl")
    ap_p.add_argument("--out-dir", default="Analysis/scoring_data/silver_global_v1")
    ap_p.add_argument("--config-json", default="Analysis/scoring_data/best_configs.json")
    ap_p.add_argument("--key", default="silver_strict_v1", help="config key to use for prepare_df + LSH keying")
    ap_p.add_argument("--limit-per-file", type=int, default=0)
    ap_p.add_argument("--seed", type=int, default=42)
    ap_p.add_argument("--workers", type=int, default=1, help="parallel shards precompute")
    ap_p.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="parallelism inside a single shard precompute (0=auto). If workers>1, keep this small to avoid oversubscription.",
    )
    ap_p.add_argument("--overwrite", action="store_true")
    ap_p.set_defaults(func=cmd_precompute)

    ap_e = sub.add_parser("build-edges")
    ap_e.add_argument("--out-dir", default="Analysis/scoring_data/silver_global_v1")
    ap_e.add_argument("--min-votes", type=int, default=6)
    ap_e.add_argument("--top-k", type=int, default=1)
    ap_e.add_argument("--threads", type=int, default=0)
    ap_e.add_argument("--memory-limit", default="80GB")
    ap_e.set_defaults(func=cmd_build_edges)

    ap_h = sub.add_parser("build-hash-edges")
    ap_h.add_argument("--out-dir", default="Analysis/scoring_data/silver_global_v1")
    ap_h.add_argument("--threads", type=int, default=0)
    ap_h.add_argument("--memory-limit", default="80GB")
    ap_h.set_defaults(func=cmd_build_hash_edges)

    ap_u = sub.add_parser("union")
    ap_u.add_argument("--out-dir", default="Analysis/scoring_data/silver_global_v1")
    ap_u.add_argument("--max-shard-id", type=int, default=279)
    ap_u.add_argument("--batch-rows", type=int, default=1_000_000)
    ap_u.add_argument("--log-every", type=int, default=10_000_000)
    ap_u.add_argument("--with-hash-edges", action="store_true")
    ap_u.add_argument("--resume", action="store_true")
    ap_u.set_defaults(func=cmd_union)

    ap_w = sub.add_parser("write-kept")
    ap_w.add_argument("--out-dir", default="Analysis/scoring_data/silver_global_v1")
    ap_w.add_argument("--max-shard-id", type=int, default=279)
    ap_w.add_argument("--overwrite", action="store_true")
    ap_w.add_argument("--verbose", action="store_true")
    ap_w.set_defaults(func=cmd_write_kept)

    args = ap.parse_args()
    if getattr(args, "threads", 0) <= 0:
        setattr(args, "threads", os.cpu_count() or 1)
    args.func(args)


if __name__ == "__main__":
    main()


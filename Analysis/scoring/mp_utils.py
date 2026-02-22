from __future__ import annotations

import multiprocessing as mp
from multiprocessing.pool import Pool


def make_nondaemon_pool(*, processes: int) -> Pool:
    """A Pool whose workers can spawn child processes.

    multiprocessing.Pool uses daemon worker processes by default, which prevents
    nested multiprocessing (e.g. shard-level parallelism + intra-shard parallelism).
    This helper creates a pool with non-daemon fork workers, so each worker can
    still use multiprocessing internally.
    """

    base_ctx = mp.get_context("fork")
    base_proc = base_ctx.Process

    class _NonDaemonProcess(base_proc):  # type: ignore[misc]
        @property
        def daemon(self) -> bool:  # pragma: no cover
            return False

        @daemon.setter
        def daemon(self, value: bool) -> None:  # pragma: no cover
            # Ignore attempts to set daemon=True inside Pool internals.
            return

    class _NonDaemonContext(type(base_ctx)):  # type: ignore[misc]
        Process = _NonDaemonProcess  # type: ignore[assignment]

    return Pool(processes=processes, context=_NonDaemonContext())


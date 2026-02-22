from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path


def _iter_code_cells(nb: dict) -> list[tuple[int, str]]:
    cells = nb.get("cells") or []
    out: list[tuple[int, str]] = []
    for idx, cell in enumerate(cells, start=1):
        if (cell.get("cell_type") or "").lower() != "code":
            continue
        src = "".join(cell.get("source") or [])
        if not src.strip():
            continue
        out.append((idx, src))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute a .ipynb file as a Python script.")
    parser.add_argument("notebook", type=Path, help="Path to .ipynb")
    parser.add_argument(
        "--stop-on-error",
        action="store_true",
        default=True,
        help="Stop at first exception (default).",
    )
    args = parser.parse_args()

    notebook_path = args.notebook.resolve()
    if not notebook_path.exists():
        raise FileNotFoundError(notebook_path)

    with notebook_path.open("r", encoding="utf-8") as f:
        nb = json.load(f)

    g = {"__name__": "__main__", "__file__": str(notebook_path)}

    for idx, src in _iter_code_cells(nb):
        print(f"\n# ==== notebook cell {idx} ====\n", flush=True)
        code = compile(src, f"{notebook_path}#cell{idx}", "exec")
        try:
            exec(code, g, g)
        except SystemExit:
            raise
        except Exception:
            traceback.print_exc()
            if args.stop_on_error:
                return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())


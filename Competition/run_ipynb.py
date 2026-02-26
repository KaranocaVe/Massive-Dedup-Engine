from __future__ import annotations

import argparse
import json
import os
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


def _load_dotenv_if_present() -> None:
    candidates = [
        os.path.join(os.getcwd(), ".env"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".env")),
    ]
    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.startswith("export "):
                        line = line[len("export ") :].lstrip()
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip()
                    if not key or key in os.environ:
                        continue
                    if len(value) >= 2 and (
                        (value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")
                    ):
                        value = value[1:-1]
                    os.environ[key] = value
        except OSError:
            pass
        break


def main() -> int:
    _load_dotenv_if_present()

    if sys.version_info[:2] != (3, 11):
        raise RuntimeError(
            "MaxCompute MaxFrame Python runtime supports cp311 (and legacy cp37/cp27). "
            "Please run this script with Python 3.11, e.g. `.venv311/bin/python`."
        )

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

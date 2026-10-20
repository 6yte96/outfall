"""Assemble the Kaggle notebook from the cell files and push it.

Keeping the cells as .py files means the notebook is generated, never
hand-edited in a JSON blob — so the training code in the kernel stays
reviewable by ruff and mypy like everything else in the repo.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
ORDER = ["cell_00_install.py", "cell_01_validate.py", "cell_02_train.py", "cell_03_export.py"]
NOTEBOOK = HERE / "worker_finetune.ipynb"


def md(title: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": [f"# {title}\n"]}


def code(path: pathlib.Path) -> dict:
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": path.read_text().splitlines(keepends=True),
    }


def main() -> int:
    cells: list[dict] = [md("Setup"), code(HERE / ORDER[0])]
    for title, name in zip(("Data and plan", "Train and score", "Export"), ORDER[1:], strict=False):
        cells.append(md(title))
        cells.append(code(HERE / name))

    nb = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.12.0"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    NOTEBOOK.write_text(json.dumps(nb, indent=1) + "\n")
    print(f"wrote {NOTEBOOK} ({len(cells)} cells)")

    cmd = sys.argv[1:] or ["kernels", "push", "-p", str(HERE)]
    print("kaggle", " ".join(cmd))
    return subprocess.call(["kaggle", *cmd])


if __name__ == "__main__":
    raise SystemExit(main())
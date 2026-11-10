#!/usr/bin/env python3
"""Check that the optional training extras are importable.

The gateway installs four packages; `outfall train` needs torch, transformers,
peft and datasets. This script reports which one is missing instead of letting
the failure surface three frames into an import chain. It is a manual probe,
not a pytest test: it needs packages the normal install deliberately omits.

    uv sync --all-extras
    uv run python tools/check_training_extras.py
"""

from __future__ import annotations

import importlib
import sys

REQUIRED = ("torch", "transformers", "peft", "datasets")


def main() -> int:
    missing: list[str] = []
    for name in REQUIRED:
        try:
            module = importlib.import_module(name)
        except ImportError:
            missing.append(name)
            continue
        print(f"{name}: {getattr(module, '__version__', '(unknown)')}")

    if not missing:
        print("\nAll training dependencies are installed.")
        return 0

    print(f"\nERROR: missing training package(s): {', '.join(missing)}", file=sys.stderr)
    print("Install the extra one of two ways:", file=sys.stderr)
    print("  pip install 'outfall[train]'", file=sys.stderr)
    print("  uv sync --all-extras   # from python/", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""The demo tooling's file extraction and verification, without a model.

Regression coverage for the 2026-12-16 Qwen4-on-Modal demo: plain Markdown
headings (`## greeting.py`) were not recognised as fence labels, so the first
file block picked up a path from the analysis bullet and the second was dropped;
the fallback verifier then printed PASS after running a test module with no
test functions. Both failures were false greens.
"""

from __future__ import annotations

import json
from pathlib import Path

from tools import agent_loop

FAILED_PLAN = """## Analysis

Mapping the placeholders in the request:

- `[file]` → `greeting.py` and `test_greeting.py` (the test must be named `test_greeting.py`)

## greeting.py

```python
def greet(name):
 return f"Hello, {name}!"
```

## test_greeting.py

```python
from greeting import greet


def test_greet():
    assert greet("Ada") == "Hello, Ada!"
```

## Command to run

```bash
uv run pytest test_greeting.py -v
```

Expected output:

```
test_greeting.py::test_greet PASSED
```
"""


def test_plain_markdown_headings_label_both_file_blocks() -> None:
    files = agent_loop.extract_files(FAILED_PLAN)
    assert files is not None
    assert [path for path, _ in files] == ["greeting.py", "test_greeting.py"]
    assert "def greet" in files[0][1]
    assert "def test_greet" in files[1][1]
    assert "uv run pytest" not in files[0][1] + files[1][1]
    assert "PASSED" not in files[0][1] + files[1][1]


def test_json_files_are_preferred_inside_a_fenced_reply() -> None:
    payload = {
        "files": [
            {"path": "greeting.py", "content": "def greet(name):\n    return name\n"},
            {
                "path": "test_greeting.py",
                "content": (
                    "from greeting import greet\n\n"
                    "def test_greet():\n    assert greet('Ada') == 'Ada'\n"
                ),
            },
        ]
    }
    plan = f"Here are the files:\n\n```json\n{json.dumps(payload)}\n```\n"
    files = agent_loop.extract_files(plan)
    assert files is not None
    assert [path for path, _ in files] == ["greeting.py", "test_greeting.py"]
    assert "def test_greet" in files[1][1]


def test_missing_second_label_recovers_by_label_order() -> None:
    plan = """Create these:
- `greeting.py`
- `test_greeting.py`

```python
def greet(name):
    return name
```

```python
from greeting import greet


def test_greet():
    assert greet("Ada") == "Ada"
```
"""
    files = agent_loop.extract_files(plan)
    assert files is not None
    assert [path for path, _ in files] == ["greeting.py", "test_greeting.py"]


def test_unlabelled_fence_is_not_guessed_as_a_file() -> None:
    assert agent_loop.extract_files("Just do this:\n```python\nprint(1)\n```\n") is None


def test_verification_passes_a_real_pytest(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    ok, report = agent_loop.verify_workspace(tmp_path)
    assert ok is True
    assert "1 passed" in report


def test_verification_refuses_a_workspace_with_no_tests(tmp_path: Path) -> None:
    # The old false pass: a file with a helper, no test function and no assert.
    (tmp_path / "test_greeting.py").write_text(
        "def greet(name):\n    return f'Hello, {name}!'\n", encoding="utf-8"
    )
    ok, report = agent_loop.verify_workspace(tmp_path)
    assert ok is False
    assert "no test functions or module-level asserts" in report


def test_verification_runs_uncollected_test_functions_in_fallback(tmp_path: Path) -> None:
    (tmp_path / "checks.py").write_text(
        "def test_ok():\n    assert 2 * 2 == 4\n", encoding="utf-8"
    )
    ok, report = agent_loop.verify_workspace(tmp_path)
    assert ok is True
    assert "checks.py::test_ok: passed" in report


def test_verification_fails_a_missing_module_in_fallback(tmp_path: Path) -> None:
    # pytest exits 2 on collection error; the fallback must not turn that into PASS.
    (tmp_path / "test_greeting.py").write_text(
        "from greeting import greet\n\ndef test_greet():\n    assert greet('Ada') == 'Hello, Ada!'\n",
        encoding="utf-8",
    )
    ok, report = agent_loop.verify_workspace(tmp_path)
    assert ok is False
    assert "No module named 'greeting'" in report

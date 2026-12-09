# 0.3.0 production package report

**Date:** 2026-12-09 · **Package:** `outfall` 0.3.0 · **Verdict:** the wheel and the
sdist are installable, licensed, metadata-clean, and run the CLI and the gateway
from a clean environment. Publishing is the only step left, and it is a human step.

Environment: Linux x86_64, system Python **3.14.10** for the clean venvs (the
package declares `>=3.12` and classifies 3.12/3.13/3.14). The release workflow
pins 3.12. The GPU worker box was not involved.

## Artifacts

Built with `cd python && rm -rf dist && uv build`. The wheel is built from the
sdist, so the sdist is proven to build the wheel.

| artifact | size | SHA256 |
|---|---|---|
| `outfall-0.3.0-py3-none-any.whl` | 410,742 B | `6b8839be4b1cc913da1dcae14ca3470e84348b7d9f393c6d95d12b424b36478a` |
| `outfall-0.3.0.tar.gz` | 359,164 B | `529a843892bfd8ae9bc7323b55b937ce121eea59fc0d16a8a78a05ffc52bc9e6` |

`uvx twine check dist/*`:

```text
Checking dist/outfall-0.3.0-py3-none-any.whl: PASSED
Checking dist/outfall-0.3.0.tar.gz: PASSED
```

## Metadata (from `outfall-0.3.0.dist-info/METADATA`, Metadata-Version 2.5)

| field | value |
|---|---|
| Name / Version | `outfall` / `0.3.0` |
| License-Expression | `MIT` (PEP 639) |
| License-File | `LICENSE` |
| Project-URL | `Homepage, https://outfall.operivora.com` |
| Project-URL | `Documentation, https://outfall.operivora.com` |
| Requires-Python | `>=3.12` |
| Classifiers | Beta, console, FastAPI, developers, sysadmins, MIT, OS-independent, Python 3 / 3.12 / 3.13 / 3.14, AI, proxy servers, security, typed |
| Runtime deps | `fastapi>=0.115`, `httpx>=0.27`, `pydantic>=2.8`, `uvicorn[standard]>=0.30` |
| Extra `train` | `datasets>=2.20`, `peft>=0.11`, `torch>=2.2`, `transformers>=4.44` |

No private repository URL and no changelog URL remain.

## Artifact contents

- **Wheel** (96 files): `outfall/py.typed`, the three dashboard assets
  (`outfall/gateway/site/{index.html,app.js,styles.css}`), and
  `outfall-0.3.0.dist-info/licenses/LICENSE`. No `tests/`, no `tools/`, no
  `__pycache__`.
- **sdist** (96 entries): `src/outfall`, `README.md`, `LICENSE`, `pyproject.toml`;
  no training artifacts, no tests, no tools, no caches.
- The license is at `dist-info/licenses/LICENSE`, not `dist-info/LICENSE`: that
  is the PEP 639 location hatchling writes, and the release workflow asserts the
  real path.

## Clean install matrix

Each venv is a fresh `python3 -m venv` outside the checkout; `pip install` from
`python/dist/`; all checks run from `/tmp` with an isolated `HOME`.

| check | wheel | sdist |
|---|---|---|
| `outfall --help` | exit 0 | exit 0 |
| `pip check` | `No broken requirements found.` | `No broken requirements found.` |
| `python -c "import outfall; print(outfall.__version__)"` | `0.3.0` | `0.3.0` |
| `outfall validate --config outfall.config.example.json` | exit 0, `config OK` | exit 0, `config OK` |
| `outfall connect pi --print --api-key test-token` | exit 0, models `router`, `local`, `guide` | exit 0, models `router`, `local`, `guide` |
| `outfall train data` | exit 2, message names the source checkout, **0 tracebacks** | exit 2, message names the source checkout, **0 tracebacks** |
| server smoke | all endpoints pass | all endpoints pass |
| `pip uninstall outfall` | clean: no files outside `site-packages`, no console script | clean: same |

`outfall validate` on a minimal `{}` config exits 1 by design, printing
`! no remote providers configured — the local worker handles every request itself
(no delegation is possible)`. The example config exits 0.

Installed `outfall train data` tail:

```text
outfall: `outfall train` needs a source checkout: the dataset builder (python/tools/rewrite_dataset) is not shipped in the wheel.
...
See docs/TRAINING-SETUP.md. Everything else — serve, chat, init, status — works from an installed wheel.
exit=2, tracebacks=0
```

## Server smoke (installed wheel, minimal config, no worker)

`outfall serve --config {} --port 0 --api-key test-token`; port read from the
`started on port <n>` line.

| request | result |
|---|---|
| `GET /health` | 200 |
| `GET /dashboard` | 200, `<title>outfall</title>`, zero occurrences of the fallback text |
| `GET /dashboard/app.js` | 200 |
| `GET /v1/models` without token | 401 |
| `GET /api/status` without token | 401 |
| `GET /v1/models` with `Authorization: Bearer test-token` | 200, ids `['router', 'guide']` (no worker configured) |
| `GET /api/status` with token | 200 |

Server tail:

```text
started on port 33947
[outfall] SIGTERM received — closing gateway…
[outfall] unloaded worker model ()
[outfall] bye
```

The same smoke passed against the sdist install (port 36867).

## Release workflow

`.github/workflows/release.yml` now runs, after `uv build`: `uvx twine check
dist/*`; a wheel-content assertion (license under `dist-info/licenses/`,
`py.typed`, the three dashboard assets; nothing from `tests/`, `tools/`, or
`__pycache__`); the existing installed-wheel smoke; and a new installed-sdist
smoke. The tag-vs-version check is unchanged. The file parses as YAML, and the
exact `uv run --isolated --with dist/outfall-*.{whl,tar.gz}` commands were run
locally: both print the console script and import ok.

## Verified / still open

**Verified on this machine:** build, metadata, license in both artifacts, wheel
and sdist contents, clean installs on Python 3.14, CLI, config validation,
harness connect output, the source-checkout failure for `train`, the gateway
server endpoints and auth, and clean uninstall.

**Still needs the GPU worker box:** real worker inference and its quality, the
worker scorecard/E2E, tool-call reliability on real hardware, and the demo run.

**Still needs a human / PyPI:** a trusted publisher on PyPI (workflow
`release.yml`, environment `pypi`), then push `v0.3.0`; the Homebrew formula's
generated resources need the sdist on PyPI first.

## Deviation from the plan

The plan asked the PyPI README to say 1,037 tests. That was the count before this
pass; §2.5 adds three packaging tests (one existing URL test was rewritten), so
the accurate count for the 0.3.0 page is **1,040**, which is what `README.md`
now says (`uv run pytest -q` → `1040 passed`). Everything else follows §2
exactly.

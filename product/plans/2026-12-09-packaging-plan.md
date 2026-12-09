# 0.3.0 — production package plan

**Date:** 2026-12-09. **Owner:** Architect. **Goal:** make 0.3.0 a proper
installable package before the production/worker test, then analyze the built
artifact — not the checkout.

## 0. Inspection — the current artifact

| Item | State |
|---|---|
| Wheel | `outfall-0.3.0-py3-none-any.whl`, 400 KB, 95 files; dashboard assets and `py.typed` included |
| sdist | `outfall-0.3.0.tar.gz`, 349 KB; `src/outfall`, `README.md`, `pyproject.toml` only |
| Console script | `outfall = outfall.cli:main`; clean-venv install verified |
| License | **missing from the wheel and the sdist**; `METADATA` has `License: MIT` text but no license file, no `License-Expression` |
| Project URLs | **point at the private GitHub repo**; `Changelog` points at a file that does not exist (`docs/CHANGELOG.md`) |
| PyPI README | **stale**: 1,014 tests, no `model: guide`, links to the private repo docs |
| `twine check` | not run in the release workflow |
| CI | builds, installed-wheel `--help` smoke; no license assertion, no sdist install, no `twine check` |
| `packaging/README.md` | says "PyPI ready — metadata complete"; not true until the above |

The product code is committed at `d4a6a3e`; this plan changes packaging and
docs only.

## 1. The package contract

A user must be able to install the artifact and run the product without the
checkout:

1. **Wheel**: pure Python, `py3-none-any`, console script, dashboard assets,
   `py.typed`, **LICENSE**, no tests/tools/caches, `twine check` clean.
2. **sdist**: `src/outfall`, `README.md`, **LICENSE**, `pyproject.toml`; builds
   the wheel; no 70 MB training artifacts; installs in a clean venv.
3. **Metadata**: name `outfall`, version `0.3.0`, MIT license expression **and**
   license file, Python >=3.12, beta classifier, 3.12/3.13/3.14, four runtime
   dependencies, `train` extra. Public URLs only: the site, not the private
   repo, not a missing changelog.
4. **PyPI README**: accurate for 0.3.0 — the hybrid, `model: guide`, 1,040 tests,
   no private-repo links, the license shipped with the package.
5. **Release**: `uv build`, `twine check`, installed-wheel smoke **and**
   installed-sdist smoke, license/asset assertions, tag==version. Publishing
   still needs the trusted publisher (human).
6. **Production analysis**: a report with artifact hashes, metadata, clean
   install matrix, CLI, server endpoints, auth, and what still needs the GPU box.

## 2. Fixes

### 2.1 License

- Add `python/LICENSE`, a byte-identical copy of the repository `LICENSE`
  (root). The canonical text lives at the root; a packaging test asserts the two
  files are identical so they cannot drift.
- `pyproject.toml`:
  - replace `license = { text = "MIT" }` with `license = "MIT"`;
  - add `license-files = ["LICENSE"]` under `[project]` (PEP 639);
  - add `"LICENSE"` to the sdist `include`.
- If the build backend rejects PEP 639, stop and report the exact error; do not
  silently fall back to a wheel without the license.

### 2.2 Public metadata

- `[project.urls]`:
  - `Homepage = "https://outfall.operivora.com"`
  - `Documentation = "https://outfall.operivora.com"`
  - remove `Repository`, `Issues`, `Changelog` while the source is private and
    the changelog file does not exist.
- `python/README.md`: no `github.com/6yte96` link; point the public docs to the
  site. Keep the source-checkout docs sentence for contributors, without a
  private URL.

### 2.3 PyPI README

`python/README.md`:
- 1,014 → **1,040 tests** (as of 0.3.0).
- Add `model: guide` to the harness quickstart: `router` default, `local`
  worker-only, `guide` consult.
- The 90.6 % dossier line: either carry the "one recorded run, one synthetic
  task" caveat or remove the number. Prefer the caveat.
- License section: "MIT. The license ships with the package (`LICENSE`)."
- No private repo link; the public docs are the site.

### 2.4 Release workflow

`.github/workflows/release.yml`, after `uv build`:
- `uvx twine check dist/*`.
- Assert the wheel contains `outfall-0.3.0.dist-info/LICENSE`, `outfall/py.typed`,
  and the three dashboard assets.
- Install the **sdist** in an isolated env and run `outfall --help` (the wheel is
  already smoked).
- Keep the tag==version check and the wheel install.

### 2.5 Packaging tests

Add to `python/tests/packaging_test.py`:
- `license == "MIT"`, `license-files` contains `LICENSE`, and
  `python/LICENSE` is byte-identical to the root `LICENSE`;
- sdist include contains `LICENSE`;
- every `[project.urls]` value is public (no `github.com/6yte96`, no missing
  changelog);
- the README has no stale `1014` and names `model: guide` (a soft check is fine;
  the important ones are the license and URLs).

### 2.6 Packaging docs

`packaging/README.md`:
- state the true channel status: PyPI is **ready after this pass**, blocked on
  the trusted publisher + tag; Homebrew/winget unchanged;
- add a "production package smoke" section with the exact commands;
- keep the "not Docker as a primary path" rule.

## 3. Production analysis

Run from a clean venv, outside the checkout:

```bash
cd python && uv build
uvx twine check dist/*
W=$(mktemp -d); python -m venv "$W/venv"
"$W/venv/bin/pip" install dist/outfall-0.3.0-py3-none-any.whl
"$W/venv/bin/outfall" --help
"$W/venv/bin/pip" check
"$W/venv/bin/python" -c "import outfall; print(outfall.__version__)"
```

Then a second venv from the **sdist** (`pip install dist/outfall-0.3.0.tar.gz`),
the same commands. Then, with a minimal config and no worker:

- `outfall validate --config <minimal>` (or `outfall config --json`);
- `outfall serve --config <minimal> --port 0 --api-key test-token` in the
  background; assert:
  - `/health` 200;
  - `/dashboard` 200 and the real asset (not the fallback);
  - `/dashboard/app.js` 200;
  - `/v1/models` 401 without the token, 200 with it, includes `router` and
    `guide`;
  - `/api/status` 401/200;
  - `outfall connect pi --print` lists `router`, `local`, `guide`;
- `outfall train` (installed) exits 2 with the "source checkout" message, no
  traceback;
- uninstall cleanly; no files left in the venv outside `site-packages`.

Write `packaging/REPORT-0.3.0.md`:
- artifact sizes and SHA256;
- metadata (license, URLs, deps, Python versions);
- clean wheel + sdist install results;
- CLI/server smoke with exact outputs;
- what is verified, what still needs the GPU worker box, what needs the PyPI
  publisher.

## 4. Acceptance

- `twine check dist/*` → PASS.
- Wheel contains `LICENSE`, `py.typed`, the three dashboard assets; no tests,
  no `tools/`, no `__pycache__`.
- sdist contains `LICENSE` and builds the wheel.
- Clean wheel install and clean sdist install both run `outfall --help`,
  `outfall validate`, `outfall connect pi --print`, and the server smoke.
- `pytest -q` green; ruff; mypy.
- `packaging/REPORT-0.3.0.md` written with the production evidence.
- No product runtime code changes.

## 5. Out of scope

- Docker as a primary channel; Homebrew/winget publication; PyPI trusted
  publisher (human); the GPU worker scorecard/E2E; the site swap.
- No version bump: this is the 0.3.0 package, not 0.3.1. A packaging fix does not
  change the product version.

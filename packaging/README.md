# packaging/

How outfall reaches a machine. One command, three artifacts
([`docs/history/ROADMAP.md`](../docs/history/ROADMAP.md) §0.2): the app is a PyPI wheel, and
`llama-server` and the GGUF are fetched at first run.

## The channels, and what each one still needs

| channel | state | blocked on |
|---|---|---|
| **PyPI + `uv`** | **ready after the 0.3.0 packaging pass** — `uv build` produces a wheel and an sdist that both carry `LICENSE`, `twine check` passes, `py.typed` and the dashboard ship, the console script runs from a clean venv installed from either artifact, and `.github/workflows/release.yml` asserts all of that on a `v*` tag | a trusted publisher configured on PyPI for this repo (workflow `release.yml`, environment `pypi`), then push the tag |
| **Homebrew tap** | formula drafted (`homebrew/outfall.rb`) | `brew update-python-resources` to generate `url`, `sha256` and the per-dependency `resource` blocks — which needs the sdist on PyPI first |
| **winget** | **not viable yet** | a native installer. See below. |
| native installers | not started | Phase 3's last item; needs signing and notarization |

## `uv` is the primary channel, and why

```bash
uvx outfall --help                 # try it, install nothing
uv tool install outfall            # keep it
outfall init                       # fetch llama-server + the worker, write the config
outfall serve --port 8787 --api-key <token>
```

`uv tool install` is the only mechanism that also solves the *Python*
prerequisite, because uv provisions its own CPython. That turns "install Python
3.12, make a venv, pip install" into one command on all three operating
systems, which is the whole reason it is first rather than `pip`.

## Homebrew is worth a tap for one reason

`depends_on "llama.cpp"`. It hands the runtime-acquisition problem
([`docs/history/ROADMAP.md`](../docs/history/ROADMAP.md) §1) to Homebrew on macOS and Linux, so
`outfall init` finds `llama-server` already on PATH and the download path is
never reached. Our own tap means no review queue.

The formula is deliberately incomplete: `url`, `sha256` and the `resource`
blocks are generated, not written. Hand-written hashes are the same mistake the
runtime acquisition refuses to make — `KNOWN_DIGESTS` is empty rather than
fabricated, because an absent digest fails loudly and a wrong one verifies
something nobody chose.

## winget cannot package this yet — a correction

An earlier version of the roadmap put a winget manifest straight after the brew
tap. That was wrong: **winget distributes installers** — `.exe`, `.msi`, or a
zipped portable — and not Python wheels. There is nothing for a manifest to
point at until the native-installer item exists, so the Windows story today is
`uv tool install outfall`, which works, and winget comes *with* the installer
rather than before it.

That ordering matters more than it looks: Windows users are the least likely to
already have uv, so they are the ones the installer is actually for.

## What is deliberately not here

- **Docker as a primary path.** No Metal passthrough on macOS and CUDA-via-WSL2
  on Windows, so it stays the server tier. The repo's `docker-compose.yml` is
  for that, not for a laptop.
- **Weights or binaries in the wheel.** PyPI's defaults are 100 MB per file and
  10 GB per project, and increase requests take weeks to months. A 2.4 GB GGUF
  is categorically out — and keeping them separate means a model update does
  not need an app release, or the reverse.
- **A vendored llama.cpp source tree.** The build is pinned
  (`llama_release.PINNED_BUILD`) and fetched; vendoring it would make the wheel
  a C++ project.

## Production package smoke

The release workflow runs these; run them by hand before a tag when the packaging
changed:

```bash
# 1. build and check the metadata
cd python
rm -rf dist && uv build
uvx twine check dist/*

# 2. the wheel, in a clean venv outside the checkout
W=$(mktemp -d); python -m venv "$W/venv"
"$W/venv/bin/pip" install dist/outfall-0.3.0-py3-none-any.whl
"$W/venv/bin/outfall" --help
"$W/venv/bin/pip" check
"$W/venv/bin/python" -c "import outfall; print(outfall.__version__)"

# 3. the sdist, the same way
S=$(mktemp -d); python -m venv "$S/venv"
"$S/venv/bin/pip" install dist/outfall-0.3.0.tar.gz
"$S/venv/bin/outfall" --help
"$S/venv/bin/pip" check

# 4. the installed gateway, no worker, a minimal config
"$W/venv/bin/outfall" serve --config /tmp/outfall-minimal.json --port 0 --api-key test-token
# then, against the port it printed:
#   /health, /dashboard, /dashboard/app.js  -> 200 (the real asset, not the fallback)
#   /v1/models, /api/status                 -> 401 without the token, 200 with it
```

The full evidence from the 0.3.0 run — hashes, install matrix, server output,
what still needs the GPU worker box or the PyPI publisher — is in
[`REPORT-0.3.0.md`](REPORT-0.3.0.md).

## Releasing

```bash
# the version lives in python/pyproject.toml; the tag must match it
git tag v0.3.0 && git push origin v0.3.0
```

That runs `release.yml`: the full suite, ruff, mypy, a tag-vs-version check, `uv
build`, `twine check`, a wheel-content assertion (license, `py.typed`, dashboard;
no tests or caches), installed-wheel and installed-sdist smoke tests from outside
the checkout, then `uv publish --trusted-publishing always`. No API token lives in
the repository — PyPI mints a short-lived one from the workflow's OIDC identity,
which is also why the publisher has to be configured there first. Until it is,
the publish job fails at its last step and nothing has been uploaded.

The tag check is not ceremony: PyPI does not allow a version to be replaced, so a
tag that disagrees with `pyproject.toml` burns a version number permanently.

## Checks that protect this

`python/tests/packaging_test.py` pins what an *installed* outfall must still be
able to do — the suite otherwise runs from a checkout, which is exactly where
installed-only failures hide. It found two: `outfall train` raised a
`ModuleNotFoundError` from three frames down, and `OUTFALL_DASHBOARD_DIR` never
applied on any install.

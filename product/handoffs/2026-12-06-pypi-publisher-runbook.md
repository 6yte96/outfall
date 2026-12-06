# PyPI publisher runbook — `outfall` 0.3.0

**Owner:** lead (the PyPI account). **Prepared by:** Product Designer.
**Date:** 2026-12-06. **Blocks:** the wheel install path and the release CTA.

## What is already true

- GitHub repo: `6yte96/outfall`.
- Workflow that publishes: `.github/workflows/release.yml`, job `publish`,
  `environment: pypi`, `permissions: id-token: write`.
- Publish command: `uv publish --trusted-publishing always`.
- Tag check: the workflow refuses a tag that disagrees with
  `python/pyproject.toml`. The version is now **0.3.0**.
- `https://pypi.org/pypi/outfall/json` returned **404** on 2026-12-06: no
  project exists under this name yet.
- `v0.2.0` is already a git tag on the 2026-10-08 commit `1fd1573`. Do not reuse
  it; this release is `v0.3.0`.

## The one manual step

Sign in at <https://pypi.org> and add a **pending trusted publisher**:

1. Account → **Publishing** → **Add a new pending publisher**.
2. Fill exactly:

   | Field | Value |
   |---|---|
   | PyPI Project Name | `outfall` |
   | Owner | `6yte96` |
   | Repository name | `outfall` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

3. Save. No API token is created or stored; the workflow mints a short-lived
   token from its OIDC identity.

If PyPI says the project name is unavailable, stop and tell the lead: the name
is the release identity and changing it changes the install command.

## GitHub side

The environment `pypi` must exist on the repository. Check:

```bash
gh api repos/6yte96/outfall/environments
```

Create it if absent:

```bash
gh api --method PUT repos/6yte96/outfall/environments/pypi
```

No secrets belong in this environment. Trusted publishing uses OIDC only. Do not
add a `PYPI_API_TOKEN`; a stored token is the thing this path exists to avoid.

## Cut the release

Only after the clean-wheel verdict and the lead's ship decision:

```bash
# from master, at the release commit, with a clean tree
git tag v0.3.0
git push origin v0.3.0
```

Then watch the `release` workflow. It re-runs the full gate at the tag: tests,
ruff (including `tools`), mypy strict, tag-vs-version, `uv build`, an installed
wheel smoke test outside the checkout, upload, publish.

## Verify the artifact

```bash
python3 -m venv /tmp/outfall-0.3.0
/tmp/outfall-0.3.0/bin/pip install outfall==0.3.0
/tmp/outfall-0.3.0/bin/outfall --help
/tmp/outfall-0.3.0/bin/python -c "import outfall; print(outfall.__version__)"
```

Expected: `0.3.0`. Then check the project page shows the wheel and the sdist, the
dashboard assets are inside the wheel, and the console script is present.

## If it goes wrong

- **Workflow fails before upload:** nothing is published; fix and re-tag a new
  version. Do not move a tag that already reached PyPI.
- **Bad wheel after upload:** yank the release on PyPI. Never reuse the version
  number; publish a new patch.
- **Tag already exists:** `v0.2.0` is taken; `v0.3.0` should be free. If it is
  not, stop — do not force-push a tag.

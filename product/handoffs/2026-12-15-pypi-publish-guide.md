# Publishing 0.3.0 to PyPI — the exact steps

**Date:** 2026-12-15. **Owner:** lead. **Repo:** `6yte96/outfall`, branch
`release/0.3.0`. **Version:** `0.3.0` (`python/pyproject.toml`). **Workflow:**
`.github/workflows/release.yml`, triggered by a `v*` tag.

The publish path is **trusted publishing (OIDC)**: no API token exists in the
repo or on your machine. PyPI mints a short-lived token from the workflow's
identity.

## 0. Pre-flight (do not skip)

```bash
cd /home/byte/Area_51/out-fall/outfall
git checkout release/0.3.0
git status --short                      # only unrelated files may be dirty
grep -n '^version' python/pyproject.toml # must print version = "0.3.0"
git log -1 --oneline
```

Then the local gate:

```bash
cd python
uv run pytest -q                       # expect 1094 passed
uv run ruff check src tests tools
uv run mypy src
uv build && uvx twine check dist/*
```

If the worker verdict is still open, stop here. The rule stands: the tag moves
if the worker gate moves, unless you explicitly decide to publish the measured
number and the gap.

## 1. Create the pending publisher on PyPI

1. Sign in at <https://pypi.org> with the account that will own `outfall`.
2. Open **Account settings → Publishing**.
3. **Add a pending publisher** → choose **GitHub**:

   | Field | Value |
   |---|---|
   | PyPI project name | `outfall` |
   | Owner | `6yte96` |
   | Repository name | `outfall` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

4. Save. It appears under "Pending publishers" until the first successful upload.

The `pypi` environment already exists in the GitHub repository settings. If it
does not, create it under **Settings → Environments** with no extra protection
rules (the workflow references it).

## 2. Prepare the GitHub release notes

Draft the body before tagging (the release uses it):

- the promises and non-promises from
  `product/releases/2026-12-08-0.3.0-lock.md`;
- the measured worker number **with its runtime**, or an explicit "next
  chapter" line if the box run is not in;
- the known gaps: single operator, guide invoked, 24 GB is 16–32k, the
  measured numbers.

`product/releases/2026-12-09-0.3.0-hybrid-beta.md` is the page delta; reuse its
wording.

## 3. Tag and push

```bash
cd /home/byte/Area_51/out-fall/outfall
git checkout release/0.3.0
git tag -a v0.3.0 -m "Outfall 0.3.0 Hybrid Beta"
git push origin v0.3.0
```

The tag must be on the commit you mean to ship. To check before pushing:

```bash
git show v0.3.0 --stat --oneline | head
```

## 4. Watch the workflow

```bash
gh run list --workflow release.yml --limit 3
gh run watch <run-id>
```

It does, in order: the full suite, ruff, mypy, the tag-vs-version check, the
build, `twine check`, the wheel smoke, the sdist smoke, then
`uv publish --trusted-publishing always`.

If the run fails before `publish`, nothing was uploaded: fix and re-tag with a
**new** version if the tag was already pushed with a wrong version. If it fails
at `publish`, nothing was uploaded either; read the error and retry.

## 5. Verify

```bash
python3 -m venv /tmp/verify && /tmp/verify/bin/pip install --upgrade pip
/tmp/verify/bin/pip install outfall
/tmp/verify/bin/outfall --help
/tmp/verify/bin/python -c "import outfall; print(outfall.__version__)"
```

Also check <https://pypi.org/project/outfall/> shows `0.3.0`, the metadata has
the MIT license and the `Homepage` URL, and PyPI renders the README.

## 6. Finish the release

```bash
gh release create v0.3.0 --title "Outfall 0.3.0 Hybrid Beta" --notes-file <notes.md>
```

Then Homebrew (`brew update-python-resources` once the sdist is on PyPI) if you
want that channel now.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| 403 / "invalid-publisher" on `uv publish` | the pending publisher fields do not match exactly (owner/repo/workflow/environment) | correct them on PyPI; the workflow file name must be `release.yml` |
| "File already exists" | `0.3.0` was already uploaded | never replace it; yank and cut `0.3.1` |
| The tag/version check fails | the tag says `v0.3.0` but `pyproject.toml` differs | fix the version, delete the tag locally and remotely, re-tag |
| The workflow does not run | the tag was pushed to a different remote or branch filter | push the tag to `6yte96/outfall` |
| `id-token` error | the `pypi` environment or `permissions` changed | restore `environment: pypi` and `id-token: write` |
| The wheel installs but `outfall` is missing | a packaging regression | run `uvx twine check dist/*` and inspect the wheel; the workflow smoke should have caught it |

## Rollback

A published version is permanent. If the artifact is wrong:

1. **Yank** it on PyPI (keeps it installable by exact pin, hides it from resolution).
2. Fix.
3. Bump to `0.3.1` and publish that. Never reuse `0.3.0`.

## What to send me

The tag SHA, the workflow run URL, and the PyPI project URL. I verify by
installing the published wheel and running the smoke.

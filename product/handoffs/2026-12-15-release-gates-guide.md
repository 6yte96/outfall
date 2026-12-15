# The two red gates — your runbook

**Date:** 2026-12-15. **Owner:** you (lead). Everything else is green or waits
on the GPU box. These are the two gates that only you can clear.

## Gate 7 — PyPI trusted publisher + the tag

The workflow is ready (`.github/workflows/release.yml`): on a `v*` tag it runs the
full gate, checks the tag against `pyproject.toml`, builds, runs `twine check`,
smokes the wheel and the sdist, then publishes with OIDC. **No API token is
needed or stored.**

### Steps

1. Log in to <https://pypi.org> as the owner of the `outfall` project name.
2. Go to **Account settings → Publishing → Add a pending publisher** and enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `outfall` |
   | Owner | `6yte96` (the GitHub org/user that owns the repo) |
   | Repository name | `outfall` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

   The `pypi` environment already exists in the GitHub repo settings.
3. Confirm the release commit is the one you mean to publish:
   `git log -1 --oneline` on `release/0.3.0`, and that
   `python/pyproject.toml` says `version = "0.3.0"`.
4. Tag and push:

   ```bash
   git checkout release/0.3.0
   git tag v0.3.0
   git push origin v0.3.0
   ```

5. Watch the `release` workflow. It must be green **at the tag**, not just on
   master.

### Acceptance

- `https://pypi.org/project/outfall/` shows `0.3.0`.
- `pip install outfall` in a clean venv, then `outfall --help`.
- The GitHub release exists with the notes.

### Rollback

PyPI never lets a version be replaced. If the wheel is bad, **yank** the release
on PyPI and cut `0.3.1`; never reuse `0.3.0`.

### What to send me to verify

The tag SHA, the workflow run URL, and the PyPI project URL. I will re-run
`pip install outfall` and the installed-wheel smoke.

## Gate 8 — the site staging swap

The site is a separate repo: `/home/byte/Area_51/out-fall/outfall-site`
(Next.js). The waitlist lives in `components/WaitlistForm.tsx`,
`components/ClosingCta.tsx`, `components/FaqSection.tsx` and
`app/privacy/page.tsx`. Deployment notes:
`docs/team/operations/deployments/{staging,production}.md`.

### The copy to apply

Use `product/releases/2026-12-09-0.3.0-hybrid-beta.md` (the page delta). Do not
build the page from `product/releases/0.3.0.md`; it is the superseded Boundary
Beta brief.

### Steps

1. Branch in `outfall-site`.
2. Remove the waitlist from the hero/closing CTA and the FAQ: the beta entry is
   the demo, not an email capture. Keep the privacy page truthful (if there is
   no signup, say what the site does collect).
3. Primary CTA:
   - **before PyPI is live:** `See the five-minute demo` (no install command);
   - **after gate 7:** `pip install outfall` as the primary action.
4. Add the limits block: the three promises, the three non-promises (guide is
   invoked, single operator, the worker is measured with the release), and the
   measured worker number **with its runtime** once the box run exists. Until
   then, say the worker is the next chapter, not a number.
5. Add the "a host you control" line for the worker host. Never "100 % local",
   "zero egress", a price, or a certification.
6. Deploy to staging; screenshot it; check the mobile view and the links.

### Acceptance

- No waitlist anywhere on staging (`grep -ri waitlist app components` is empty
  or only historical docs).
- The CTA works and points at the demo/install.
- The limits block is visible above the fold or one click away.
- No claim that is not in the delta.

### Order

The site swap should land **with or after** the tag, not before: a page that says
`pip install outfall` while PyPI returns 404 is worse than a waitlist. You can
stage it now and flip the CTA when gate 7 is green.

### What to send me to verify

The staging URL and the branch/commit. I will read the page against the delta and
flag any claim that is not allowed.

## The order I recommend

1. Stage the site now (gate 8, CTA on the demo).
2. Run the box (scorecard + hybrid E2E + §6) and get the QA verdict.
3. Configure the PyPI publisher (gate 7), then tag.
4. Flip the site CTA to the install and publish the launch post.

If the worker gate is still open on the day you want to tag, the tag moves; the
site staging does not have to.

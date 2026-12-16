# Cloud GPU worker — prepared handoff for DevOps

> **Outcome 2026-12-16 — superseded prep note.** The run used **Qwen4-35B-A3B-FP8**
> on one H100 with the Qwen4 vLLM image (not the Qwen3-Coder pins below);
> see the executed result in
> [`2026-12-16-qwen4-modal-evaluation-evidence.md`](2026-12-16-qwen4-modal-evaluation-evidence.md)
> and [`ADR-002`](../../docs/team/architecture/ADR-002-qwen4-worker.md). The
> pins/commands in this page are retained as the preparation record only.

**Date:** 2026-12-16. **Prepared by:** Architect/Backend prep. **Owner of execution:** DevOps
Engineer. **Verdict after the run:** QA. **Runbook (single source of truth for commands):**
[`docs/team/operations/runbooks/worker-host.md`](../../docs/team/operations/runbooks/worker-host.md).

## Outcome wanted

Engine split: **vLLM is the server / cloud GPU box engine** (this run); **llama.cpp is the
laptop / local engine**.

Run the **0.3.0 measured worker** on a cloud GPU and return the evidence: the proper-worker
scorecard (base + `--required` arms), the 256k proof, the live hybrid E2E on that worker,
and the stop/cleanup confirmation. This is the remaining measurement gate for the Hybrid
Beta; it is not a new feature.

## Prepared now (no GPU spend yet)

- **Runbook updated 2026-12-16** with the prepared **Modal Server** path (one deploy
  command, pinned image digest + model revision, Modal Proxy Token auth, H100 80 GB,
  persistent HF volume, warm/cold rules), the gateway wiring, scorecard commands, E2E
  steps, failure playbook, teardown, and the non-Modal dedicated-box fallback.
- **Internal build** of the current tree (includes the managed vLLM runner and auth
  probes and server/laptop engine targets): branch `release/0.3.0`, commit `00d2a17`:
  - `python/dist/outfall-0.3.0-py3-none-any.whl` — sha256
    `4f08054b5d5c536a9731b366aa498e40d2cb6a82358287eebb1739b4ce348632`
  - `python/dist/outfall-0.3.0.tar.gz` — sha256
    `35c66885ddbf15db7ca324e055e657ce5eb02bf19c56413ebca3bd9d5ee94491`
  - Verified: `twine check` PASSED; clean-venv import of `VllmRunner` and `outfall --help`
    work; 1,114 tests pass; ruff/mypy strict clean.
  - **Not the PyPI 0.3.0** (that release predates the vLLM runner and is MIT). Install by
    path or rebuild from the commit; the exact commands are in runbook §0/§4.
- **Pins verified 2026-12-16:**
  - Model `Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8`, revision
    `dcaee4d4dfc5ee71ad501f01f530e5652438fde0` (HF API: exists, not gated).
  - Image `docker.io/vllm/vllm-openai@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56`
    (v0.35.0; entrypoint is `vllm serve`; Docker Hub manifest checked).
  - Runtime flags: `qwen3_xml` parser, `fp8` KV, `max-model-len 262144`, vLLM 0.35.0.
    Do not pass the old `--disable-log-requests` flag — in v0.35 request logging is off by
    default; the prepared command uses `--disable-uvicorn-access-log`.
- Modal CLI is installed at `/home/byte/.local/bin/modal` (1.7.0) and a workspace profile
  is configured on this machine; no GPU has been started by this preparation.

## DevOps steps (details in the runbook)

1. Confirm Modal auth/billing and capacity (`modal profile current`, `modal billing summary`);
   read the trust-boundary warning in the runbook header (synthetic data only; never shared
   GPU; never `--unauthenticated`).
2. Create the worker Proxy Token (`modal workspace proxy-tokens create --name outfall-worker`);
   store the secret, never commit or echo it.
3. Run the prepared `modal server deploy` command in runbook §2 (H100, pinned image/model,
   HF volume, `min_containers=1` for the session). Warm and verify with the loop + native
   tool-call smoke in §3.
4. Install the prepared wheel on the gateway host; write the `0600` config from §4
   (`provider: openai`, `baseUrl: ${WORKER_URL}/v1`, `modelPath: qwen3-coder-30b`,
   `nCtx: 262144`, `apiKey: ${OUTFALL_WORKER_TOKEN}`); confirm `/api/status` worker is
   `ready` with `contextMax 262144`.
5. Run the scorecard (§5) with the exact runtime labels; the `--required` arm too. Keep
   the pre-existing TokenLab scorecards untouched; outputs are dated under `packaging/`.
6. Run the hybrid E2E (§6) with the approved frontier config and Pi; capture crossing
   evidence and the eight results.
7. **Stop billing:** `modal app stop outfall-worker -y`; delete volumes if not reused;
   delete the worker Proxy Token; remove the local config/secrets; report timings/cost.

## Evidence to return

The bundle checklist is runbook §10. At minimum: pins (`modal server info
outfall-worker/Server --json`), warm-up/tool-smoke output, 256k numbers, both scorecard
JSON/MD pairs, `/api/status` worker block, E2E results + crossing/dashboard agreement,
startup log excerpt, and cleanup confirmation. QA signs the verdict; no worker number is
published before QA.

## Hard stops

- Worker not on the pinned revision/vLLM version, or `--max-model-len` below the claim on
  80 GB → stop and report; do not call it the 256k worker.
- Auth `401/403` on `/v1/models` → token/RBAC problem; fix before any scorecard run.
- `--min-containers 1` left running is billable per second — stop after the session.
- No real user/customer data on the rented host; no secrets in repo, logs, or the handoff.

**Cost note:** `--min-containers 1` runs one H100 from deploy until `modal app stop`;
check `modal billing summary` / current Modal pricing before starting. The prepared path
has not launched any GPU.

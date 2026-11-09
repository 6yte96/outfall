"""relay_worker.py — run the Outfall worker on a Colab GPU, wired to your router.

Paste the whole file into one Colab code cell and run it. It serves the worker
OpenAI-compatible on the notebook, punches a public HTTPS URL through a
cloudflare quick tunnel (no account, no token), and prints the exact value to
paste into your dashboard's WORKER CONNECT box (/dashboard → LOCAL WORKER →
connect endpoint).

The relay is **bearer-gated**: a quick tunnel is a public HTTPS URL for the
session, so every route answers 401 unless `Authorization: Bearer <token>`
carries the token printed below. Set OUTFALL_RELAY_TOKEN to keep it stable
across re-runs.

Why this is the right shape:

- **The router owns the prompt.** `core/router.py` prepends the worker system
  prompt to every call, and that prompt is what the fine-tune was trained
  against. This relay adds nothing of its own — it forwards your messages
  through the model's chat template exactly as received, so the adapter
  behaves here the way it did on the held-out split.
- **The privacy gate stays home.** The gate runs in the router on your
  machine, before anything is sent. Pointing the worker at Colab moves the
  *weights*, not the boundary.
- **Streaming is not optional.** `remote_worker.py` sets `stream=true`
  whenever the client streams, so this serves both shapes.

Status: this relay is the adapter A/B path (chat-template, no tool grammar);
the protocol-aligned worker cell for Colab is `colab_worker.py` in this
directory. Note (docs/STATUS.md §6): this relay renders with the model's chat
template rather than `render_worker_prompt()`, so it is not where the
fine-tuned worker's numbers are taken.

Kaggle instead of Colab: the notebook has no inbound network at all, so a
relay cannot be reached there — use Colab for this file.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading

# --------------------------------------------------------------- 1. packages
subprocess.run(
    [sys.executable, "-m", "pip", "install", "-q", "transformers", "peft", "fastapi", "uvicorn"],
    check=True,
)

import torch  # noqa: E402

if not torch.cuda.is_available():
    raise SystemExit("no GPU visible — Runtime → Change runtime type → GPU, then rerun this cell")

gpu = torch.cuda.get_device_name(0)
vram_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
print(f"GPU: {gpu} ({vram_gb:.0f} GB)")

# ------------------------------------------------------- 2. model + adapter
# The adapter is what `outfall train fit` produced. Colab reads it from Drive
# so it survives the session. Without one we serve the base instruct model —
# still a working worker, just an untrained one that delegates more.
BASE = os.environ.get("OUTFALL_BASE", "Qwen/Qwen2.5-1.5B-Instruct")
ADAPTER = os.environ.get("OUTFALL_ADAPTER", "/content/drive/MyDrive/outfall/adapter")

from peft import PeftModel  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForCausalLM.from_pretrained(BASE, device_map="auto", torch_dtype=torch.float16)
if os.path.isdir(ADAPTER):
    model = PeftModel.from_pretrained(model, ADAPTER).merge_and_unload()
    print(f"adapter merged from {ADAPTER} — the worker writes its own DELEGATE briefs")
else:
    print(f"no adapter at {ADAPTER} — serving the base model (set OUTFALL_ADAPTER to change)")
model.eval()

# ----------------------------------------------------------------- 3. server
import secrets  # noqa: E402

from fastapi import Depends, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from transformers import TextIteratorStreamer  # noqa: E402

def _relay_token() -> str:
    """The bearer token that gates this relay. On a quick tunnel the endpoint
    is a public HTTPS URL for the whole session — `trycloudflare` does not list
    them, but a URL seen once is a URL anyone can call. The token is printed in
    the WORKER CONNECT block below. Set OUTFALL_RELAY_TOKEN to keep one value
    stable across re-runs (otherwise it is fresh per run, by design)."""
    return os.environ.get("OUTFALL_RELAY_TOKEN") or secrets.token_urlsafe(24)


RELAY_TOKEN = _relay_token()


def _authorized(authorization: str) -> None:
    """Constant-time compare on every input: this header arrives from the
    public internet, so it is exactly the input worth hardening."""
    ok = secrets.compare_digest(authorization.encode(), f"Bearer {RELAY_TOKEN}".encode())
    if not ok:
        raise HTTPException(status_code=401, detail="relay token required")


app = FastAPI(title="outfall worker relay", dependencies=[Depends(_authorized)])


class Chat(BaseModel):
    model: str = "outfall-worker"
    messages: list[dict] = []
    max_tokens: int = 512
    temperature: float = 0.7
    stream: bool = False


def _generate(body: Chat, on_token=None) -> tuple[str, int, int]:
    """One completion. The chat template consumes the messages as-is: the
    system prompt in `messages` came from the router and is the one the
    fine-tune trained on, so re-deriving or replacing it would change worker
    behaviour away from its measured numbers."""
    text = tok.apply_chat_template(body.messages, tokenize=False, add_generation_prompt=True)
    inputs = tok(text, return_tensors="pt").to(model.device)
    prompt_len = int(inputs["input_ids"].shape[1])

    kwargs: dict = {
        "max_new_tokens": body.max_tokens,
        "pad_token_id": tok.eos_token_id,
    }
    if body.temperature > 0:
        kwargs.update({"temperature": body.temperature, "do_sample": True})

    if on_token is None:
        with torch.no_grad():
            out = model.generate(**inputs, **kwargs)
        gen = tok.decode(out[0][prompt_len:], skip_special_tokens=True)
        return gen, prompt_len, int(out.shape[1] - prompt_len)

    # Streaming: a producer thread feeds TextIteratorStreamer so the SSE
    # response starts before generation finishes (a 1.5B on a T4 takes seconds;
    # the client would otherwise see nothing and time out).
    streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True)
    kwargs["streamer"] = streamer
    err: list[BaseException] = []

    def _run() -> None:
        try:
            with torch.no_grad():
                model.generate(**inputs, **kwargs)
        except BaseException as exc:  # noqa: BLE001 — surfaced to the generator
            err.append(exc)
            streamer.end()

    threading.Thread(target=_run, daemon=True).start()
    pieces: list[str] = []
    for piece in streamer:
        pieces.append(piece)
        on_token(piece)
    if err:
        raise err[0]
    gen = "".join(pieces)
    return gen, prompt_len, len(tok(gen, add_special_tokens=False)["input_ids"])


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "gpu": gpu,
        "base": BASE,
        "adapter": os.path.basename(ADAPTER) if os.path.isdir(ADAPTER) else None,
    }


@app.get("/v1/models")
def models() -> dict:
    return {
        "object": "list",
        "data": [{"id": "outfall-worker", "object": "model", "created": 0, "owned_by": "worker"}],
    }


@app.post("/v1/chat/completions")
def chat(body: Chat):
    if not body.stream:
        gen, pin, pout = _generate(body)
        return {
            "id": "chatcmpl-worker",
            "object": "chat.completion",
            "model": body.model,
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": gen}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": pin, "completion_tokens": pout, "total_tokens": pin + pout},
        }

    def sse():
        # The router parses OpenAI SSE: `choices[0].delta.content` per event,
        # a `usage` event when present, and `[DONE]` to close.
        q: queue.Queue[str | None] = queue.Queue()
        tokens: list[str] = []

        def on_token(piece: str) -> None:
            tokens.append(piece)
            q.put(piece)

        def run() -> None:
            try:
                _generate(body, on_token=on_token)
            except BaseException as exc:  # noqa: BLE001
                q.put(f"ERROR: {exc}")
            finally:
                q.put(None)

        threading.Thread(target=run, daemon=True).start()
        prompt_est = sum(len(str(m.get("content", ""))) for m in body.messages) // 4
        while True:
            piece = q.get()
            if piece is None:
                break
            if piece.startswith("ERROR:"):
                yield f"data: {json.dumps({'error': {'message': piece[6:]}})}\n\n"
                break
            yield f"data: {json.dumps({'id': 'chatcmpl-worker', 'object': 'chat.completion.chunk', 'model': body.model, 'choices': [{'index': 0, 'delta': {'content': piece}, 'finish_reason': None}]})}\n\n"
        comp = len(tokens)
        yield f"data: {json.dumps({'id': 'chatcmpl-worker', 'object': 'chat.completion.chunk', 'model': body.model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': prompt_est, 'completion_tokens': comp, 'total_tokens': prompt_est + comp}})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream")


# --------------------------------------------------------------- 4. tunnel
# cloudflared quick tunnel: a public https:// URL with no account and no
# token — ngrok needs an authtoken and tailscale needs a node, neither of
# which a throwaway Colab notebook has.
subprocess.run(["wget", "-q", "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64", "-O", "/usr/local/bin/cloudflared"], check=True)
os.chmod("/usr/local/bin/cloudflared", 0o755)

tunnel = subprocess.Popen(
    ["cloudflared", "tunnel", "--url", "http://127.0.0.1:8999", "--no-autoupdate"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)

public_url = ""
for line in tunnel.stdout:  # type: ignore[union-attr]
    print(line.rstrip())
    if "trycloudflare.com" in line:
        public_url = line[line.find("https://") :].strip().split()[0]
        break

# ------------------------------------------------------- 5. serve + handoff
import uvicorn  # noqa: E402

config_block = {
    "baseUrl": f"{public_url}/v1" if public_url else "http://<tunnel>/v1",
    "model": "outfall-worker",
    "apiKey": RELAY_TOKEN,
}
print("=" * 68)
print("WORKER CONNECT — paste this into /dashboard → LOCAL WORKER")
print("=" * 68)
print(json.dumps(config_block, indent=2))
print("=" * 68)
print("Then in your router's repo: keep privacy enabled — the gate runs on")
print("your machine, not here. This cell only holds the weights.")
print("=" * 68)

uvicorn.run(app, host="127.0.0.1", port=8999, log_level="warning")

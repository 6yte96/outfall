import type { StatusSnapshot } from "./api"

export function GuidePanel(props: { status: StatusSnapshot | null }): JSX.Element {
  const worker = props.status?.worker
  const providers = props.status?.providers ?? []
  return (
    <div className="space-y-6 text-sm text-black font-medium bg-white">
      <B n="Local worker — Ollama (easiest)" live={worker ? `LOADED ${worker.modelId}` : undefined}>
        <p>
          Ollama is a single-binary local runner. The router talks to it over HTTP — no file paths, no
          build step.
        </p>
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`# on the server (install once)
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b                # any tag works

curl http://localhost:11434/api/tags  # verify`}</pre>
        <p>
          Then in <b className="text-black font-extrabold">CONFIG → LOCAL WORKER</b>: runner <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">Ollama</code>, model tag{" "}
          <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">qwen2.5:3b</code>, base url <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">http://localhost:11434</code>, context{" "}
          <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">4096</code>. Save — worker reloads live.
        </p>
      </B>

      <B n="Local worker — node-llama-cpp (GGUF)">
        <p>
          Fully in-process, no separate daemon. Point it at a GGUF file on disk; all layers can go to GPU.
        </p>
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`mkdir -p /models && cd /models
wget https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf`}</pre>
        <p>
          Runner <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">node-llama-cpp</code>, path <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">/models/qwen2.5-3b-instruct-q4_k_m.gguf</code>, gpu layers <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">-1</code>.
        </p>
      </B>

      <B n="Local worker — any OpenAI-compatible server">
        <p>
          vLLM, llama.cpp server, LM Studio, or an <b className="text-black font-extrabold">unsloth</b> export served by any of them. Point the router at the <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">/v1</code> endpoint.
        </p>
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`llama-server -m unsloth-export.gguf -c 4096 --host 0.0.0.0 --port 8000

# unsloth → Ollama instead
ollama create qwen2.5-unsloth -f Modelfile   # FROM ./unsloth-export.gguf
ollama run qwen2.5-unsloth`}</pre>
      </B>

      <B n="Remote providers" live={providers.length ? `${providers.length} REGISTERED` : undefined}>
        <p>
          Any number, via <b className="text-black font-extrabold">CONFIG → REMOTE PROVIDERS → ADD PROVIDER</b>. <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">openai-compat</code> covers deepseek, openai, vllm, groq, together… — <code className="bg-black text-white px-1.5 py-0.5 rounded font-mono text-xs font-bold">anthropic</code> for Claude.
        </p>
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`name        deepseek            type openai-compat
base url    https://api.deepseek.com/v1
models      deepseek-chat, deepseek-reasoner
api key     sk-…
price       0.27 / 1.10  ($ per Mtok)
quota       5h rolling · 2,000,000 tokens · reset 04:00`}</pre>
        <ul className="list-disc list-inside space-y-1 font-semibold">
          <li><b>Accounts</b> — one key per line; calls round-robin and fail over.</li>
          <li><b>Quota</b> — 5h rolling, or daily/monthly reset at HH:MM.</li>
          <li><b>Keys</b> — stored safely on router, never exposed.</li>
        </ul>
      </B>

      <B n="Delegation">
        <p>The worker is the default brain; targets route matching tasks to remote models.</p>
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`task pattern        provider   model
^(fix|refactor|write|build)  deepseek  deepseek-chat
(no pattern = all)           worker    (local)`}</pre>
      </B>

      <B n="Quick reference — endpoints">
        <pre className="bg-black text-white font-mono text-xs p-4 rounded-xl overflow-x-auto leading-relaxed border-2 border-black font-bold">{`POST /v1/chat/completions   OpenAI-compatible (SSE streaming)
POST /v1/messages           Anthropic-compatible (SSE)
GET  /v1/models             both, shape sniffed from x-api-key
GET  /api/status            live state used by this dashboard
GET  /api/events            SSE event stream
GET  /api/audit             privacy audit log
GET/POST /api/config        read / apply configuration`}</pre>
      </B>
    </div>
  )
}

function B(props: { n: string; live?: string; children: React.ReactNode }): JSX.Element {
  return (
    <div className="bg-white border-2 border-black rounded-xl p-6 space-y-3 shadow-xs text-black">
      <h3 className="text-base font-extrabold text-black flex items-center justify-between">
        <span>{props.n}</span>
        {props.live && <span className="text-xs font-mono font-bold text-black border border-black px-2 py-0.5 rounded bg-white">{props.live}</span>}
      </h3>
      {props.children}
    </div>
  )
}
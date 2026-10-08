import CopyCommand from "@/components/CopyCommand";
import Simulator from "@/components/Simulator";
import { COMPARISON, FAQ } from "@/lib/simulator";

export default function Page() {
  return (
    <>
      <header className="nav">
        <div className="container nav-inner">
          <a href="#" className="brand">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            </svg>
            <span>Alone Router</span>
          </a>
          <ul className="nav-links">
            <li><a href="#gate">The gate</a></li>
            <li><a href="#how">How it works</a></li>
            <li><a href="#compare">Comparison</a></li>
            <li><a href="#install">Install</a></li>
            <li><a href="#faq">FAQ</a></li>
          </ul>
          <a
            className="btn btn-ghost"
            href="https://github.com/6yte96/alone-router"
            target="_blank"
            rel="noreferrer"
            style={{ padding: "0.45rem 0.85rem", fontSize: "0.875rem" }}
          >
            GitHub
          </a>
        </div>
      </header>

      <main>
        {/* ------------------------------------------------------------ hero */}
        <section className="hero">
          <div className="container">
            <span className="eyebrow">
              <span className="dot" />
              v0.2.0 · MIT · local-first
            </span>

            <h1>
              Frontier capability, <span className="accent">without shipping your machine.</span>
            </h1>

            <p>
              A small model on your own hardware answers what it can. When a task genuinely needs a
              stronger model, the request is <strong>generalised on your machine first</strong> — file
              paths, hostnames, repository and organisation names, internal addresses, ticket ids and
              credentials never cross the boundary.
            </p>

            <div className="cta-row">
              <a className="btn btn-primary" href="#install">
                Install
              </a>
              <a className="btn btn-ghost" href="#gate">
                See the gate
              </a>
            </div>

            <CopyCommand />

            <div className="stats">
              <div className="stat">
                <div className="value green">0</div>
                <div className="label">Machine context that leaves</div>
                <div className="desc">
                  Measured across a 3B and a 7B worker: paths, repo names, internal IPs and home
                  directories all replaced with placeholders before the call.
                </div>
              </div>
              <div className="stat">
                <div className="value green">0</div>
                <div className="label">Models in the privacy decision</div>
                <div className="desc">
                  Regex plus a Luhn check. There is nothing to persuade, and untrusted content cannot
                  change the verdict.
                </div>
              </div>
              <div className="stat">
                <div className="value green">1</div>
                <div className="label">Base URL to change</div>
                <div className="desc">
                  OpenAI and Anthropic compatible. Point your SDK at localhost and the gate is in
                  the path.
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* --------------------------------------------------------- the gate */}
        <section className="section" id="gate">
          <div className="container">
            <span className="tag">The gate</span>
            <h2>Here is the actual output, not a mock-up.</h2>
            <p className="section-intro">
              Every panel below was produced by running Alone Router&rsquo;s own generalisation and
              redaction code. It does not summarise your code or rewrite it — it replaces machine
              context with labelled placeholders, which is a smaller promise and one you can check.
            </p>
            <Simulator />
          </div>
        </section>

        {/* ------------------------------------------------------- how it works */}
        <section className="section" id="how">
          <div className="container">
            <span className="tag">Design</span>
            <h2>What the worker owns, and what the gate guarantees.</h2>
            <p className="section-intro">
              The split is deliberate. Anything that could leak is a deterministic rule; anything
              that benefits from intelligence is the model&rsquo;s judgement.
            </p>

            <div className="grid-3">
              <div className="card">
                <span className="icon" aria-hidden>
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                  </svg>
                </span>
                <h3>The gate is the floor</h3>
                <p>
                  Paths, hosts, repo and org names, internal addresses, ticket ids — then
                  credential-shaped values, then a rescan and a block. No model is involved at any
                  stage. A weak worker cannot leak, because the floor does not care what the worker
                  wrote.
                </p>
              </div>

              <div className="card">
                <span className="icon violet" aria-hidden>
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 3v18M5 8l7-5 7 5M5 16l7 5 7-5" />
                  </svg>
                </span>
                <h3>The worker writes the brief</h3>
                <p>
                  When it escalates, the DELEGATE line is a task written for someone who cannot see
                  your machine. A fine-tuned worker produces this well; an untrained one still
                  cannot leak, it just writes a blunter brief. Hardware buys quality, not safety.
                </p>
              </div>

              <div className="card">
                <span className="icon cyan" aria-hidden>
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M4 7h16M4 12h10M4 17h6" />
                  </svg>
                </span>
                <h3>Every call is on the record</h3>
                <p>
                  Append-only JSONL: what was sent, to which provider and model, and what was
                  removed. That log records matched values as evidence, so it stays local and is
                  treated as sensitive in its own right.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* -------------------------------------------------------- comparison */}
        <section className="section" id="compare">
          <div className="container">
            <span className="tag">Comparison</span>
            <h2>Where the boundary actually is.</h2>
            <p className="section-intro">
              A cloud proxy promises to handle your data carefully. Alone Router removes the
              identifying parts before the request is made, so the promise is not load-bearing.
            </p>

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Concern</th>
                    <th scope="col">Direct cloud API</th>
                    <th scope="col">Cloud proxy</th>
                    <th scope="col">Alone Router</th>
                  </tr>
                </thead>
                <tbody>
                  {COMPARISON.map((row) => (
                    <tr key={row.factor}>
                      <td>{row.factor}</td>
                      <td>{row.cloud}</td>
                      <td>{row.proxy}</td>
                      <td>{row.alone}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        {/* ----------------------------------------------------------- install */}
        <section className="section" id="install">
          <div className="container">
            <div className="install">
              <div>
                <span className="tag">Install</span>
                <h2>Change one base URL.</h2>
                <p className="section-intro" style={{ marginBottom: "1.25rem" }}>
                  Alone Router is an OpenAI- and Anthropic-compatible gateway. Point any client at
                  it and the gate sits in the path. The agent loop and tool calling belong to your
                  harness, not to the router.
                </p>
                <p style={{ margin: 0, fontSize: "0.9375rem", color: "var(--text-faint)" }}>
                  Python 3.12+. MIT licensed.
                </p>
              </div>

              <div className="code">
                <div className="code-bar">
                  <span>client.ts</span>
                  <span>one line</span>
                </div>
                <pre>
                  <code>
                    <span className="cm">{"// any OpenAI-compatible client"}</span>{"\n"}
                    <span className="kw">import</span> OpenAI <span className="kw">from</span>{" "}
                    <span className="str">&quot;openai&quot;</span>;
                    {"\n\n"}
                    <span className="kw">const</span> client = <span className="kw">new</span>{" "}
                    <span className="prop">OpenAI</span>({"{"}
                    {"\n  "}
                    <span className="del">- baseURL: &quot;https://api.openai.com/v1&quot;,</span>
                    {"\n  "}
                    <span className="add">
                      + baseURL: &quot;http://127.0.0.1:8787/v1&quot;,
                    </span>
                    {"\n  "}
                    <span className="prop">apiKey</span>: process.env.<span className="prop">ALONE_TOKEN</span>,
                    {"\n}"}
                    {"\n\n"}
                    <span className="cm">{"// model: \"router\" is the default — worker first,"}</span>
                    {"\n"}
                    <span className="cm">{"// escalate only when the work genuinely needs it"}</span>
                    {"\n"}
                    <span className="kw">const</span> res = <span className="kw">await</span> client.
                    <span className="prop">chat</span>.
                    <span className="prop">completions</span>.<span className="prop">create</span>({"{"}
                    {"\n  "}
                    <span className="prop">model</span>: <span className="str">&quot;router&quot;</span>,
                    {"\n  "}
                    <span className="prop">messages</span>: [prompt],
                    {"\n}"}
                    {"\n"}
                  </code>
                </pre>
              </div>
            </div>
          </div>
        </section>

        {/* --------------------------------------------------------------- faq */}
        <section className="section" id="faq">
          <div className="container">
            <span className="tag">Honest answers</span>
            <h2>What this does not do.</h2>
            <p className="section-intro">
              The examples above are captured from a real run of the privacy code, and a script
              re-checks every string against it so the page cannot drift into lying. The browser
              is not executing the gate here. These are the limits either way.
            </p>

            <div className="faq">
              {FAQ.map((item) => (
                <details key={item.q}>
                  <summary>{item.q}</summary>
                  <p>{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        {/* ------------------------------------------------------------ banner */}
        <section className="section">
          <div className="container">
            <div className="banner">
              <h2>Keep the capability. Keep the machine.</h2>
              <p>
                Run it on your own hardware. Read the audit log. Nothing about it asks you to
                trust a promise.
              </p>
              <div className="cta-row">
                <a
                  className="btn btn-primary"
                  href="https://github.com/6yte96/alone-router"
                  target="_blank"
                  rel="noreferrer"
                >
                  Read the source
                </a>
                <a className="btn btn-ghost" href="#install">
                  Install
                </a>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="container footer-inner">
          <div>Alone Router — MIT licensed. You own your data.</div>
          <div className="footer-links">
            <a href="#gate">The gate</a>
            <a href="#compare">Comparison</a>
            <a href="https://github.com/6yte96/alone-router" target="_blank" rel="noreferrer">
              GitHub
            </a>
            <a href="https://pypi.org/project/alone-router/" target="_blank" rel="noreferrer">
              PyPI
            </a>
          </div>
        </div>
      </footer>
    </>
  );
}
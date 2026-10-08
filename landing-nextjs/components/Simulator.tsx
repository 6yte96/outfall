"use client";

import { useMemo, useState } from "react";
import { SCENARIOS, type Scenario } from "@/lib/simulator";

/**
 * Renders text with the gate's placeholders highlighted.
 *
 * The placeholders are matched by shape (`[word]` / `[REDACTED:word]`) rather than
 * by index, so the highlight always lines up with what the reader is looking at
 * and cannot drift out of sync with the string.
 */
function Highlighted({ text }: { text: string }) {
  const parts = useMemo(
    () => text.split(/(\[[A-Za-z]+(?::[a-z-]+)?\])/g).filter((p) => p !== ""),
    [text],
  );

  return (
    <>
      {parts.map((part, i) => {
        const m = /^\[([A-Za-z]+)(?::([a-z-]+))?\]$/.exec(part);
        if (!m) {
          return <span key={i}>{part}</span>;
        }
        // Only the credential stage emits the `REDACTED:` prefix. `[ENV]` and
        // `[file]` come from the generalisation stage — colouring them as
        // credentials would misreport which stage did the work.
        const isCred = m[1].toUpperCase() === "REDACTED";
        return (
          <code key={i} className={isCred ? "ph cred" : "ph"}>
            {part}
          </code>
        );
      })}
    </>
  );
}

export default function Simulator() {
  const [active, setActive] = useState(SCENARIOS[0].id);
  const scenario: Scenario = SCENARIOS.find((s) => s.id === active) ?? SCENARIOS[0];

  const removed = [...scenario.generalised, ...scenario.credentials];

  return (
    <div>
      <div className="tabs" role="tablist" aria-label="Example scenarios">
        {SCENARIOS.map((s) => (
          <button
            key={s.id}
            role="tab"
            aria-selected={s.id === active}
            className="tab"
            onClick={() => setActive(s.id)}
          >
            {s.label}
          </button>
        ))}
      </div>

      <div className="gate">
        <div className="gate-bar">
          <span className="status">
            <span className="dot" />
            Privacy gate · deterministic, no model involved
          </span>
          <span className="meta">
            {removed.length} item{removed.length === 1 ? "" : "s"} replaced
          </span>
        </div>

        <div className="gate-grid">
          <div className="gate-col">
            <div className="col-head">
              <span className="col-title danger">On your machine</span>
              <span className="col-sub">What you asked, verbatim</span>
            </div>
            <div className="gate-body">{scenario.before}</div>
          </div>

          <div className="gate-col">
            <div className="col-head">
              <span className="col-title safe">What the frontier model receives</span>
              <span className="col-sub">
                Actual output from generalise.py + detector.py
              </span>
            </div>
            <div className="gate-body">
              <Highlighted text={scenario.after} />
            </div>
          </div>
        </div>

        <div className="gate-foot">
          {scenario.note}
          <div className="tags">
            {scenario.generalised.map((g) => (
              <span key={g} className="chip">
                {g}
              </span>
            ))}
            {scenario.credentials.map((c) => (
              <span key={c} className="chip cred">
                {c}
              </span>
            ))}
            {scenario.survives.map((s) => (
              <span key={s} className="chip stays" title="Not removed by the gate">
                {s} — kept
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
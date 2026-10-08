"use client";

import { useState } from "react";

const INSTALL = "uvx --from alone-router alone-router serve --api-key $(openssl rand -hex 24)";

export default function CopyCommand() {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(INSTALL);
    } catch {
      // Clipboard can be blocked by permissions or a non-secure origin. The text
      // is selectable either way, so failing quietly is better than a dead button.
      return;
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  }

  return (
    <button type="button" className="cmd" onClick={copy} aria-label="Copy install command">
      <span className="prompt">$</span>
      <span>{INSTALL}</span>
      {copied && <span className="copied">copied</span>}
    </button>
  );
}
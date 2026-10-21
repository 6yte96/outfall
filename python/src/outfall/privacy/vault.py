"""Reversible placeholders for one request — the answer side of the gate.

The gate generalises machine context outbound: paths, hosts, emails and project
names become `[file]`, `[host]`, `[email]`, `[project]`. The remote model can
only answer about those placeholders, so its answer comes back the same way —
and without a way back, every answer that mentions the user's own work costs
fidelity:

    outbound: "update [file] for [project]"   remote: "I updated [file]…"

The vault is the way back, and it is deliberately small:

* **Per request, in memory, dropped with the response.** Nothing about it is
  serialised into events, audit entries, or the request log — the placeholder
  map is itself the sensitive artefact. Events keep showing what crossed.
* **Conservative on ambiguity.** If a request contained two distinct emails,
  both became `[email]`; replacing every `[email]` with either one would be a
  lie. Only placeholders with a single distinct original rehydrate; the rest
  stay placeholders on the way back.
* **Stream-safe.** `RehydratingTap` holds back a partial `[…]` token at the
  end of a chunk, so a placeholder split across chunks is never emitted raw.

The vault is not a redaction bypass: credential placeholders
(`[REDACTED:email]`) are never registered, so redacted secrets cannot come
back. It only moves *machine-context placeholders* back to the client side of
the boundary.
"""

from __future__ import annotations

from collections.abc import Callable

# A held-back partial that grows past this is not a placeholder — it is prose
# with an unclosed bracket, and holding it any longer would stall the stream.
# Real placeholders (`[REDACTED:aws-access-key]`) are well under this.
_MAX_HOLD = 64


class PlaceholderVault:
    """Placeholder → original map for one request. Never serialised."""

    def __init__(self) -> None:
        self._values: dict[str, set[str]] = {}

    def register(self, placeholder: str, original: str) -> None:
        original = original.strip()
        if not original:
            return
        self._values.setdefault(placeholder, set()).add(original)

    @property
    def empty(self) -> bool:
        return not self._values

    def rehydrate(self, text: str) -> str:
        """Replace unambiguous placeholders with their originals."""
        if not text or self.empty:
            return text
        for placeholder, values in self._values.items():
            if len(values) != 1 or placeholder not in text:
                continue
            (original,) = values
            text = text.replace(placeholder, original)
        return text


def _split_safe(text: str) -> tuple[str, str]:
    """Split into (emit_now, hold_back) so no partial placeholder escapes."""
    if "[" not in text:
        return text, ""
    idx = text.rfind("[")
    tail = text[idx:]
    if "]" in tail or len(tail) > _MAX_HOLD:
        return text, ""
    return text[:idx], tail


class RehydratingTap:
    """Chunk transformer that rehydrates without splitting placeholders.

    Wraps the router's `on_token` sink for one remote attempt. The caller must
    call `flush()` when the attempt ends, so the final held-back tail is
    delivered.
    """

    def __init__(self, vault: PlaceholderVault, sink: Callable[[str], None]) -> None:
        self._vault = vault
        self._sink = sink
        self._pending = ""
        # How many characters this attempt has already delivered upstream. Once
        # this is non-zero the response is committed: SSE cannot unsend a delta,
        # so the router must not append another provider's answer to it.
        self.emitted = 0

    def push(self, chunk: str) -> None:
        if not chunk:
            return
        self._pending += chunk
        safe, self._pending = _split_safe(self._pending)
        out = self._vault.rehydrate(safe)
        if out:
            self.emitted += len(out)
            self._sink(out)

    def flush(self) -> None:
        if not self._pending:
            return
        out = self._vault.rehydrate(self._pending)
        self._pending = ""
        if out:
            self.emitted += len(out)
            self._sink(out)


__all__ = ["PlaceholderVault", "RehydratingTap"]

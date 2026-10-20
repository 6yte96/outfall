"""Pure outbound policy — what may leave, and how much may be spent.

Everything here is a function of config and estimates: no I/O, no models, no
clock. The router calls it at chain-build time, so the delegation path and the
teacher path are governed by the same arithmetic instead of two hand-rolled
conditionals that can drift apart.

Two rules live here:

* **The gate.** `legacyDelegation` used to disable the privacy gate outright at
  two separate call sites. It no longer does. The only switch for the gate is
  `privacy.enabled`, and `gate_warnings` says so out loud when a config still
  carries the legacy key, so the dashboard can show the truth instead of a
  silent bypass.
* **The budget.** `maxCost` used to be prose in the prompt ("stay within a $X
  budget") that nothing measured. With per-provider pricing in config it
  becomes arithmetic: the dollar bound is converted into a hard output-token
  cap, and a target whose price already exceeds the budget before it answers is
  skipped before anything leaves.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from outfall.contracts import PrivacyConfig, ProviderConfig


class ConfigLike(Protocol):
    """The slice of config this module reads.

    Both `RouterConfig` and the `ConfigManager` view over it satisfy this, so
    policy stays decoupled from how config is held.
    """

    @property
    def providers(self) -> list[ProviderConfig]: ...

    @property
    def privacy(self) -> PrivacyConfig | None: ...

    @property
    def legacy_delegation(self) -> bool | None: ...

# The hard ceiling for any single remote answer, in tokens. Matches the old
# unconditional `max_tokens or 4096` default, so behaviour is unchanged for
# configs with no pricing and no budget.
DEFAULT_TOKEN_CEILING = 4096

# Below this, an "enforced budget" is indistinguishable from a broken call:
# the target is skipped instead of being asked for a 3-token answer.
MIN_USEFUL_TOKENS = 64


def estimate_tokens(chars: int) -> int:
    """Chars→tokens at the usual ~4 chars/token heuristic."""
    return max(1, chars // 4)


@dataclass(frozen=True)
class Budget:
    """The enforced bound for one remote attempt."""

    token_cap: int
    # The configured dollar cap this was derived from, when one exists.
    dollars: float | None
    # True when the token cap came from pricing arithmetic rather than the
    # plain default ceiling.
    price_enforced: bool

    def cap_with(self, explicit: int | None) -> int:
        """The effective cap: caller's request, bounded by the budget."""
        if explicit is None:
            return self.token_cap
        return min(explicit, self.token_cap)


def pricing_for(config: ConfigLike, provider_name: str) -> tuple[float, float] | None:
    """(input_per_mtok, output_per_mtok) for a provider, or None without pricing.

    Pricing is looked up regardless of `enabled`: a target can be reached
    through an injected/deps provider while its config entry is disabled, and
    the price table is what the budget arithmetic needs either way.
    """
    for p in config.providers:
        if p.name == provider_name and p.pricing is not None:
            return (p.pricing.input_per_mtok, p.pricing.output_per_mtok)
    return None


def budget_for(
    *,
    max_cost: float | None,
    pricing: tuple[float, float] | None,
    est_input_tokens: int,
    ceiling: int = DEFAULT_TOKEN_CEILING,
) -> Budget | None:
    """Convert a dollar cap into a hard token cap.

    Returns None when the attempt cannot be afforded: the input alone already
    costs what the budget allows. The caller skips the target (and says so in
    the event stream) rather than sending a request that is over budget before
    the model writes a token.

    Without a configured cap or without pricing there is nothing to enforce,
    so the plain token ceiling applies and `price_enforced` is False.
    """
    if max_cost is None or pricing is None:
        return Budget(token_cap=ceiling, dollars=max_cost, price_enforced=False)
    price_in, price_out = pricing
    if price_out <= 0:
        return Budget(token_cap=ceiling, dollars=max_cost, price_enforced=True)
    spent_on_input = est_input_tokens / 1_000_000 * price_in
    remaining = max_cost - spent_on_input
    if remaining <= 0:
        return None
    affordable = int(remaining / price_out * 1_000_000)
    if affordable < MIN_USEFUL_TOKENS:
        return None
    return Budget(token_cap=min(ceiling, affordable), dollars=max_cost, price_enforced=True)


def gate_warnings(config: ConfigLike) -> list[str]:
    """Config combinations around the gate that deserve to be said out loud.

    Surfaced in `/api/status` (and therefore the dashboard), replacing the
    silent bypass `legacyDelegation` used to be.
    """
    warns: list[str] = []
    privacy = config.privacy
    if config.legacy_delegation:
        if privacy is not None and privacy.enabled:
            warns.append(
                "legacyDelegation is accepted but no longer bypasses the privacy gate — "
                "the gate only turns off with privacy.enabled=false"
            )
        else:
            warns.append("legacyDelegation is set and the privacy gate is off (privacy.enabled=false)")
    if privacy is not None and privacy.mode == "rewrite":
        warns.append('privacy.mode "rewrite" is a legacy alias and behaves as "redact"')
    return warns


__all__ = [
    "DEFAULT_TOKEN_CEILING",
    "MIN_USEFUL_TOKENS",
    "Budget",
    "budget_for",
    "estimate_tokens",
    "gate_warnings",
    "pricing_for",
]

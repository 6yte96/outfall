"""Model discovery — ask a provider which models its key can actually use.

The dashboard's add-key form calls this through `POST /api/providers/models`:
paste a key, see the provider's real model list, click instead of typing ids
from memory. Two wire shapes exist among supported providers:

- OpenAI-compatible: `GET {base}/models` with `Authorization: Bearer <key>`,
  answering `{"data": [{"id": ...}, ...]}`. Some hosts return `{"models": [...]}`
  or a bare array, so the parser is lenient; it never invents an id.
- Anthropic: `GET /v1/models` with `x-api-key` + `anthropic-version`,
  answering `{"data": [{"id": ...}], "has_more": bool, "last_id": str}` —
  paginated, and this follows the pages.

Discovery changes no config and is not part of any request path: one short
request per invocation. Errors are raised as `DiscoveryError` with a message
meant for the person at the form, not a stack trace.
"""

from __future__ import annotations

from typing import Any

import httpx

DISCOVERY_TIMEOUT = 15.0
ANTHROPIC_BASE = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"
_MAX_PAGES = 3


class DiscoveryError(Exception):
    """A discovery failure with a message the form can display as-is."""


def _normalise_base(base_url: str, kind: str) -> str:
    """Return the base the provider client would actually use.

    Anthropic's provider pins its base URL (and ignores `baseUrl` in config),
    so discovery mirrors that rather than pretending a proxy is in play.
    """
    if kind == "anthropic":
        return ANTHROPIC_BASE
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise DiscoveryError("set a base URL first")
    if "://" not in base:
        base = "https://" + base
    # A bare host ("https://api.openai.com") most likely means its /v1 API.
    try:
        path = httpx.URL(base).path
    except Exception:
        raise DiscoveryError(f"'{base}' is not a valid URL") from None
    if path in ("", "/"):
        base += "/v1"
    return base


def _ids_from_payload(payload: Any) -> list[str]:
    """Collect model ids from every shape we have seen, without inventing any."""
    if isinstance(payload, list):
        items: list[Any] = payload
    elif isinstance(payload, dict):
        raw = payload.get("data")
        if not isinstance(raw, list):
            raw = payload.get("models")
        items = raw if isinstance(raw, list) else []
    else:
        return []
    out: list[str] = []
    for item in items:
        mid: Any = item
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name") or item.get("model")
        if isinstance(mid, str) and mid.strip():
            out.append(mid.strip())
    return out


def _http_error(status: int, url: str, text: str) -> DiscoveryError:
    snippet = " ".join((text or "").split())[:120]
    if status in (401, 403):
        return DiscoveryError(f"the provider rejected this key (HTTP {status})")
    if status == 404:
        return DiscoveryError(f"no /models endpoint at {url} — check the base URL")
    if status == 429:
        return DiscoveryError("the provider is rate-limiting this key (HTTP 429) — try again shortly")
    return DiscoveryError(f"HTTP {status} from {url}" + (f": {snippet}" if snippet else ""))


async def list_models(
    kind: str,
    base_url: str,
    api_key: str,
    *,
    timeout: float = DISCOVERY_TIMEOUT,
) -> list[str]:
    """Ask the provider for its model ids. Sorted and de-duplicated."""
    if kind not in ("openai-compat", "anthropic"):
        raise DiscoveryError(f"unknown provider type '{kind}'")
    if not api_key or not api_key.strip():
        raise DiscoveryError("enter an API key first")
    base = _normalise_base(base_url, kind)
    headers = (
        {"x-api-key": api_key.strip(), "anthropic-version": API_VERSION}
        if kind == "anthropic"
        else {"Authorization": f"Bearer {api_key.strip()}"}
    )
    found: list[str] = []
    try:
        async with httpx.AsyncClient(
            base_url=base,
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        ) as client:
            params: dict[str, Any] = {}
            if kind == "anthropic":
                params["limit"] = 1000
            for _ in range(_MAX_PAGES):
                res = await client.get("/models", params=params or None)
                if res.status_code >= 400:
                    raise _http_error(res.status_code, str(res.request.url), res.text)
                try:
                    payload = res.json()
                except ValueError:
                    raise DiscoveryError(
                        f"{base} answered but not with JSON — is this a model API?"
                    ) from None
                found.extend(_ids_from_payload(payload))
                if kind != "anthropic" or not isinstance(payload, dict):
                    break
                if not payload.get("has_more") or not payload.get("last_id"):
                    break
                params = {"limit": 1000, "after_id": payload["last_id"]}
    except DiscoveryError:
        raise
    except httpx.ConnectError:
        raise DiscoveryError(f"cannot reach {base} — check the base URL and network") from None
    except httpx.TimeoutException:
        raise DiscoveryError(f"no answer from {base} within {timeout:.0f}s") from None
    except httpx.HTTPError as err:
        raise DiscoveryError(f"request to {base} failed: {type(err).__name__}") from None

    return sorted(dict.fromkeys(found), key=str.casefold)

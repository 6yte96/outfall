"""Port of `src/tools/web.ts` — fetch + search tools with host allow-list."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

from .types import Tool, ToolContext, ToolResult
from .util import req_str, truncate

FETCH_TIMEOUT_SEC = 15
MAX_REDIRECTS = 5

_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
}


@dataclass
class WebOptions:
    search_base_url: str | None = None
    allowed_hosts: list[str] | None = None


def _hostname_blocked(hostname: str | None) -> bool:
    if not hostname:
        return True
    host = hostname.strip(".").lower()
    if host in _BLOCKED_HOSTS or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not ip.is_global


def _host_allowed(hostname: str | None, allowed: list[str] | None) -> bool:
    if _hostname_blocked(hostname):
        return False
    if not allowed:
        return True
    assert hostname is not None
    host = hostname.strip(".").lower()
    allowed_set = {h.strip(".").lower() for h in allowed}
    return host in allowed_set


def _with_query(base: str, extra: dict[str, str]) -> str:
    parsed = urlparse(base)
    q = dict(parse_qsl(parsed.query, keep_blank_values=True))
    q.update(extra)
    return urlunparse(parsed._replace(query=urlencode(q)))


def create_web_tools(ctx: ToolContext, opts: WebOptions | None = None) -> list[Tool]:
    allowed = opts.allowed_hosts if opts and opts.allowed_hosts else None
    search_base = opts.search_base_url if opts else None

    async def fetch(args: dict, _ctx: ToolContext) -> ToolResult:
        url = req_str(args, "url")
        if not url:
            return ToolResult(ok=False, output="web.fetch requires a url", error="missing url")
        current = url
        try:
            async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SEC, follow_redirects=False) as client:
                for _ in range(MAX_REDIRECTS + 1):
                    try:
                        parsed = urlparse(current)
                    except ValueError:
                        return ToolResult(ok=False, output=f"invalid url: {current}", error="invalid url")
                    if parsed.scheme not in ("https", "http"):
                        return ToolResult(ok=False, output="only http(s) URLs are allowed", error="protocol denied")
                    if not _host_allowed(parsed.hostname, allowed):
                        return ToolResult(
                            ok=False,
                            output=f"host not allowed: {parsed.hostname}",
                            error="host denied",
                        )
                    res = await client.get(current)
                    if res.is_redirect:
                        loc = res.headers.get("location")
                        if not loc:
                            return ToolResult(
                                ok=False,
                                output="redirect missing Location",
                                error="redirect denied",
                            )
                        current = urljoin(str(res.url), loc)
                        continue
                    text = res.text
                    if res.status_code >= 400:
                        return ToolResult(ok=False, output=truncate(ctx, text), error=f"HTTP {res.status_code}")
                    return ToolResult(ok=True, output=truncate(ctx, text))
            return ToolResult(ok=False, output="too many redirects", error="redirect denied")
        except Exception as err:
            return ToolResult(ok=False, output=f"web.fetch failed: {err}", error=str(err))

    async def search(args: dict, _ctx: ToolContext) -> ToolResult:
        query = req_str(args, "query")
        if not query:
            return ToolResult(ok=False, output="web.search requires a query", error="missing query")
        if not search_base:
            return ToolResult(
                ok=False,
                output="web.search is not configured (set tools.web.searchBaseUrl)",
                error="not configured",
            )
        try:
            max_results = min(int(args.get("maxResults", 8)), 20)
        except (TypeError, ValueError):
            max_results = 8
        try:
            url = _with_query(search_base, {"q": query, "max": str(max_results)})
            parsed = urlparse(url)
            if parsed.scheme not in ("https", "http") or _hostname_blocked(parsed.hostname):
                return ToolResult(ok=False, output="web.search base URL is not allowed", error="host denied")
            async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SEC, follow_redirects=False) as client:
                res = await client.get(url)
            if res.status_code >= 400:
                return ToolResult(
                    ok=False,
                    output=f"web.search failed: HTTP {res.status_code}",
                    error=f"HTTP {res.status_code}",
                )
            return ToolResult(ok=True, output=truncate(ctx, res.text))
        except Exception as err:
            return ToolResult(ok=False, output=f"web.search failed: {err}", error=str(err))

    return [
        Tool("web.fetch", "Fetch a URL and return its text content. Args: { url, maxChars? }", fetch),
        Tool("web.search", "Search the web. Args: { query, maxResults? }", search),
    ]


__all__ = ["WebOptions", "create_web_tools"]

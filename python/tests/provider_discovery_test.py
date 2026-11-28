"""Model discovery — the add-key form's picker, respx-mocked and hermetic.

`list_models` is the only place that knows how to ask a provider "which models
does this key have". Pinning the wire here keeps the dashboard honest: the form
shows what the provider actually answered, not the catalog's stale sample.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from outfall.providers.discovery import DiscoveryError, list_models


@respx.mock
async def test_openai_compatible_models_are_sorted_and_deduped() -> None:
    route = respx.get("https://api.example.com/v1/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "z-model"}, {"id": "a-model"}, {"id": "a-model"}]},
        )
    )
    models = await list_models("openai-compat", "https://api.example.com/v1", "sk-test")
    assert models == ["a-model", "z-model"]
    assert route.calls[0].request.headers["authorization"] == "Bearer sk-test"


@respx.mock
async def test_a_bare_host_gets_its_v1_and_lenient_shapes_parse() -> None:
    route = respx.get("https://api.example.com/v1/models").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "m1"}, "m2"]})
    )
    assert await list_models("openai-compat", "https://api.example.com", "k") == ["m1", "m2"]
    assert route.called


@respx.mock
async def test_anthropic_pages_with_its_headers() -> None:
    respx.get("https://api.anthropic.com/v1/models").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"data": [{"id": "claude-b"}], "has_more": True, "last_id": "claude-b"},
            ),
            httpx.Response(200, json={"data": [{"id": "claude-a"}], "has_more": False}),
        ]
    )
    models = await list_models("anthropic", "", "sk-ant")
    assert models == ["claude-a", "claude-b"]
    first, second = respx.calls[0].request, respx.calls[1].request
    assert first.headers["x-api-key"] == "sk-ant"
    assert first.headers["anthropic-version"] == "2023-06-01"
    assert second.url.params["after_id"] == "claude-b"


@respx.mock
async def test_a_rejected_key_is_a_readable_error() -> None:
    respx.get("https://api.example.com/v1/models").mock(return_value=httpx.Response(401, json={"error": "bad"}))
    with pytest.raises(DiscoveryError) as err:
        await list_models("openai-compat", "https://api.example.com/v1", "sk-bad")
    assert "rejected" in str(err.value) and "401" in str(err.value)


@respx.mock
async def test_a_missing_models_endpoint_says_so() -> None:
    respx.get("https://api.example.com/v1/models").mock(return_value=httpx.Response(404))
    with pytest.raises(DiscoveryError) as err:
        await list_models("openai-compat", "https://api.example.com/v1", "k")
    assert "no /models endpoint" in str(err.value)


@respx.mock
async def test_an_unreachable_host_is_a_readable_error() -> None:
    respx.get("https://api.example.com/v1/models").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(DiscoveryError) as err:
        await list_models("openai-compat", "https://api.example.com/v1", "k")
    assert "cannot reach" in str(err.value)


async def test_missing_key_and_unknown_type_are_readable_errors() -> None:
    with pytest.raises(DiscoveryError):
        await list_models("openai-compat", "https://api.example.com/v1", "  ")
    with pytest.raises(DiscoveryError):
        await list_models("mystery", "https://api.example.com/v1", "k")

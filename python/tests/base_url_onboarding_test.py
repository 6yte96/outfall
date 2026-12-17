"""Base URL first onboarding snippets (ADR-004)."""

from __future__ import annotations

from outfall.gateway.onboarding import base_urls, startup_lines


def test_base_urls_cover_openai_and_anthropic_roots() -> None:
    urls = base_urls("http://127.0.0.1:8787/")
    assert urls == {
        "gateway": "http://127.0.0.1:8787",
        "openai": "http://127.0.0.1:8787/v1",
        "anthropic": "http://127.0.0.1:8787",
    }


def test_startup_lines_put_base_url_and_all_surfaces_first() -> None:
    lines = startup_lines(
        "http://127.0.0.1:8787",
        ["router", "guide", "qwen4-35b-a3b", "deepseek-chat", "router"],
    )
    text = "\n".join(lines)
    assert lines[0].startswith("base url:  http://127.0.0.1:8787/v1")
    assert "http://127.0.0.1:8787 (Anthropic Messages)" in lines[0]
    assert lines[1] == "models:    router, guide, qwen4-35b-a3b, deepseek-chat"
    assert "OPENAI_BASE_URL=http://127.0.0.1:8787/v1" in text
    assert "wire_api=responses" in text
    assert "ANTHROPIC_BASE_URL=http://127.0.0.1:8787" in text
    assert "/v1/capabilities" in text
    assert "Certified / Recipe / Gap" in text
    assert "Pi is optional" in text
    assert "outfall connect pi" in text


def test_startup_lines_never_embed_a_literal_key() -> None:
    lines = startup_lines("http://127.0.0.1:8787", ["router"])
    text = "\n".join(lines)
    assert "sk-" not in text
    assert "Bearer <gateway-key>" in text
    assert "OPENAI_API_KEY=<gateway-key>" in text
    assert "ANTHROPIC_API_KEY=<gateway-key>" in text


def test_startup_lines_bound_a_long_model_list() -> None:
    models = ["router", *[f"model-{i}" for i in range(20)]]
    text = "\n".join(startup_lines("http://127.0.0.1:8787", models))
    assert "models:    router, model-0" in text
    assert "… (+9 more)" in text
    assert "model-19" not in text


def test_startup_lines_default_to_router_with_no_models() -> None:
    assert startup_lines("http://127.0.0.1:8787", [])[1] == "models:    router"

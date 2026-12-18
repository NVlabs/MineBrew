from __future__ import annotations

import pytest

from minebrew.gateway.detection import APIType, Route, api_family, extract_model, route


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/v1/chat/completions", Route(APIType.OPENAI_CHAT)),
        ("/openai/v1/chat/completions/", Route(APIType.OPENAI_CHAT)),
        ("/v1/responses", Route(APIType.OPENAI_RESPONSES)),
        ("/v1/messages", Route(APIType.ANTHROPIC)),
        ("/v1/messages/count_tokens", Route(APIType.ANTHROPIC, counts_tokens=True)),
        ("/v1beta/models/policy:generateContent", Route(APIType.GOOGLE)),
        ("/v1beta/models/policy:streamGenerateContent", Route(APIType.GOOGLE)),
        ("/v1beta/models/policy:countTokens", Route(APIType.GOOGLE, counts_tokens=True)),
    ],
)
def test_route_matches_whole_endpoints(path, expected) -> None:
    assert route(path) == expected


@pytest.mark.parametrize(
    "path",
    ["/v1/messages/batches", "/v1/chat/completions/abc", "/v1/responses/compact", "/v1/embeddings", "/generate"],
)
def test_other_endpoints_have_no_route(path) -> None:
    assert route(path) is None


def test_api_family_picks_the_error_shape() -> None:
    assert api_family("/v1/messages/batches", {}) == APIType.ANTHROPIC
    assert api_family("/v1/complete", {"Anthropic-Version": "2023-06-01"}) == APIType.ANTHROPIC
    assert api_family("/v1beta/models/policy:embedContent", {}) == APIType.GOOGLE
    assert api_family("/v1/embeddings", {}) == APIType.OPENAI_CHAT


def test_extract_model_defaults_by_api_family() -> None:
    assert extract_model(APIType.OPENAI_CHAT, {"model": "requested-model"}) == "requested-model"
    assert extract_model(APIType.GOOGLE, {}) == "gemini-pro"
    assert extract_model(APIType.ANTHROPIC, {}) == "unknown"

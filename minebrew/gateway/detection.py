# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Route an agent's POST to the API it speaks, by its endpoint alone."""

from __future__ import annotations

from enum import Enum
from typing import Any, NamedTuple


class APIType(str, Enum):
    ANTHROPIC = "anthropic"
    OPENAI_CHAT = "openai_chat"
    OPENAI_RESPONSES = "openai_responses"
    GOOGLE = "google"


class Route(NamedTuple):
    api_type: APIType
    counts_tokens: bool = False


# Matched against the end of the path, so a client's base-URL prefix does not matter.
_ROUTES = {
    "/v1/chat/completions": Route(APIType.OPENAI_CHAT),
    "/v1/responses": Route(APIType.OPENAI_RESPONSES),
    "/v1/messages": Route(APIType.ANTHROPIC),
    "/v1/messages/count_tokens": Route(APIType.ANTHROPIC, counts_tokens=True),
    ":generateContent": Route(APIType.GOOGLE),
    ":streamGenerateContent": Route(APIType.GOOGLE),
    ":countTokens": Route(APIType.GOOGLE, counts_tokens=True),
}


def route(path: str) -> Route | None:
    """The route of a whole endpoint path (query string excluded), or None for any other path."""
    path = path.rstrip("/")
    return next((r for suffix, r in _ROUTES.items() if path.endswith(suffix)), None)


def api_family(path: str, headers: dict[str, str]) -> APIType:
    """The API whose error shape answers an unknown endpoint."""
    lower = {k.lower() for k in headers}
    if "anthropic-version" in lower or "/messages" in path:
        return APIType.ANTHROPIC
    if "x-goog-api-key" in lower or ":" in path.rsplit("/", 1)[-1]:
        return APIType.GOOGLE
    return APIType.OPENAI_CHAT


def extract_model(api_type: APIType, body: dict[str, Any]) -> str:
    """Extract the model name from the request body based on API type."""
    if api_type == APIType.GOOGLE:
        # Google model is usually in the URL path, not body
        return body.get("model", "gemini-pro")
    return body.get("model", "unknown")

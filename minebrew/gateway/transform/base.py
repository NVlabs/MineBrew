# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Base transformer interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseTransformer(ABC):
    """Abstract base class for API transformers.

    Transforms requests from source API format to OpenAI format (for the
    inference backend), and transforms responses back to source API format.
    """

    @abstractmethod
    def transform_request(self, body: dict[str, Any]) -> dict[str, Any]:
        """Transform request body to OpenAI format for the inference backend."""
        pass

    @abstractmethod
    def transform_response(
        self,
        response: dict[str, Any],
        original_request: dict[str, Any],
    ) -> dict[str, Any]:
        """Transform response back to source API format."""
        pass

    def transform_stream_chunk(
        self,
        chunk: dict[str, Any],
        original_request: dict[str, Any],
        is_first: bool = False,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """Transform a streaming chunk to source API format. Called only when `create_stream_state` returns None."""
        raise NotImplementedError

    def create_stream_state(self, original_request: dict[str, Any]) -> Any | None:
        """Create per-request stream state when chunk transforms need memory."""
        return None

    @staticmethod
    def _content_to_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict):
                    text = block.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            return "\n".join(parts)
        return str(content) if content else ""

    def _image_parts(self, content: Any) -> list[dict[str, Any]]:
        if not isinstance(content, list):
            return []
        return [
            part for part in content if isinstance(part, dict) and part.get("type") == "image_url"
        ]

    def _cached_prompt_tokens(self, usage: dict[str, Any]) -> int:
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict):
            cached = details.get("cached_tokens")
            if isinstance(cached, int):
                return cached
        cached = usage.get("cached_tokens")
        return cached if isinstance(cached, int) else 0

    @classmethod
    def _merge_developer_role(cls, request: dict[str, Any]) -> dict[str, Any]:
        """Rename 'developer' role to 'system' and merge all system messages into one."""
        messages = request.get("messages")
        if not isinstance(messages, list):
            return request

        # Rename developer -> system
        normalized = [
            {**msg, "role": "system"} if isinstance(msg, dict) and msg.get("role") == "developer" else msg
            for msg in messages
        ]

        # Merge multiple system messages into one at the top
        system_parts: list[str] = []
        non_system: list[Any] = []
        for msg in normalized:
            if isinstance(msg, dict) and msg.get("role") == "system":
                text = cls._content_to_text(msg.get("content", ""))
                if text:
                    system_parts.append(text)
            else:
                non_system.append(msg)

        if system_parts:
            request["messages"] = [
                {"role": "system", "content": "\n\n".join(system_parts)},
                *non_system,
            ]
        else:
            request["messages"] = non_system
        return request

    def _normalize_request(self, request: dict[str, Any]) -> dict[str, Any]:
        """Merge system roles. Training-signal params (logprobs, token ids) are added later by the inference engine."""
        return self._merge_developer_role(request)

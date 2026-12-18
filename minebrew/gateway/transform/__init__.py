# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Transform manager: dispatches to the right transformer by API type."""

from minebrew.gateway.detection import APIType
from minebrew.gateway.transform.anthropic import AnthropicTransformer
from minebrew.gateway.transform.base import BaseTransformer
from minebrew.gateway.transform.google import GoogleTransformer
from minebrew.gateway.transform.openai_chat import OpenAIChatTransformer
from minebrew.gateway.transform.openai_responses import OpenAIResponsesTransformer


class TransformManager:
    """Route to the correct transformer based on detected API type."""

    def __init__(self):
        self._transformers: dict[APIType, BaseTransformer] = {
            APIType.ANTHROPIC: AnthropicTransformer(),
            APIType.OPENAI_CHAT: OpenAIChatTransformer(),
            APIType.OPENAI_RESPONSES: OpenAIResponsesTransformer(),
            APIType.GOOGLE: GoogleTransformer(),
        }

    def get(self, api_type: APIType) -> BaseTransformer:
        return self._transformers[api_type]

# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Image content conversion helpers for gateway API transformers."""

from __future__ import annotations

import re
from typing import Any

_DATA_URL_RE = re.compile(r"^data:(?P<mime_type>[^;,]+);base64,(?P<data>.*)$", re.DOTALL)


def is_image_mime_type(mime_type: Any) -> bool:
    return isinstance(mime_type, str) and mime_type.lower().startswith("image/")


def make_data_url(mime_type: str, data: str) -> str:
    if data.startswith("data:"):
        return data
    return f"data:{mime_type};base64,{data}"


def parse_data_url(url: str) -> tuple[str, str] | None:
    match = _DATA_URL_RE.match(url)
    if not match:
        return None
    mime_type = match.group("mime_type")
    if not is_image_mime_type(mime_type):
        return None
    return mime_type, match.group("data")


# OpenAI's image_url.detail only accepts these values; vLLM rejects anything
# else. Harnesses send their own (e.g. codex's "original"), so drop unknowns
# rather than forward a value that 400s the whole image request.
_VALID_IMAGE_DETAILS = frozenset({"auto", "low", "high"})


def openai_image_url_block(url: str, *, detail: Any = None) -> dict[str, Any]:
    image_url: dict[str, Any] = {"url": url}
    if isinstance(detail, str) and detail in _VALID_IMAGE_DETAILS:
        image_url["detail"] = detail
    return {"type": "image_url", "image_url": image_url}


def openai_text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def openai_image_url(block: dict[str, Any]) -> str | None:
    image_url = block.get("image_url")
    if isinstance(image_url, str) and image_url:
        return image_url
    if isinstance(image_url, dict):
        url = image_url.get("url")
        if isinstance(url, str) and url:
            return url
    return None


def openai_content_from_text_and_images(parts: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    has_image = any(part.get("type") == "image_url" for part in parts)
    if has_image:
        return parts
    return "\n".join(
        part.get("text", "")
        for part in parts
        if part.get("type") == "text" and isinstance(part.get("text"), str)
    )


IMAGE_NOTE = "[An image was attached here. This model reads no images, so the image was left out.]"


def without_images(request: dict[str, Any]) -> dict[str, Any]:
    """The chat request with ``IMAGE_NOTE`` in place of every image, for engines that read none.

    Such an engine refuses the whole request, and an agent that sends an image whatever it was told about the
    model, as Codex does, ends its session on that. A message left with text alone gets it as one string, as
    the transformers write a message that never held an image. The request itself is not changed.
    """
    messages = request.get("messages")
    if not isinstance(messages, list):
        return request
    kept = []
    for message in messages:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list) and any(
            isinstance(block, dict) and block.get("type") == "image_url" for block in content
        ):
            parts = [
                openai_text_block(IMAGE_NOTE)
                if isinstance(block, dict) and block.get("type") == "image_url"
                else block
                for block in content
            ]
            if all(isinstance(part, dict) and part.get("type") == "text" for part in parts):
                parts = openai_content_from_text_and_images(parts)
            message = {**message, "content": parts}
        kept.append(message)
    return {**request, "messages": kept}


def openai_responses_input_content_to_chat(content: Any) -> str | list[dict[str, Any]]:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content) if content else ""

    parts: list[dict[str, Any]] = []
    for block in content:
        if isinstance(block, str):
            parts.append(openai_text_block(block))
            continue
        if not isinstance(block, dict):
            continue

        block_type = block.get("type")
        if block_type in ("input_text", "output_text", "text"):
            text = block.get("text")
            if isinstance(text, str):
                parts.append(openai_text_block(text))
            continue
        if block_type in ("input_image", "image_url"):
            url = openai_image_url(block)
            if url:
                parts.append(openai_image_url_block(url, detail=block.get("detail")))

    return openai_content_from_text_and_images(parts)


def anthropic_content_to_openai_chat(content: Any) -> str | list[dict[str, Any]]:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content) if content else ""

    parts: list[dict[str, Any]] = []
    for block in content:
        if isinstance(block, str):
            parts.append(openai_text_block(block))
            continue
        if not isinstance(block, dict):
            continue

        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if isinstance(text, str):
                parts.append(openai_text_block(text))
            continue
        if block_type == "image":
            image = anthropic_image_to_openai_chat(block)
            if image:
                parts.append(image)
            continue
        if block_type == "document":
            text = anthropic_document_to_text(block)
            if text:
                parts.append(openai_text_block(text))

    return openai_content_from_text_and_images(parts)


def anthropic_document_to_text(block: dict[str, Any]) -> str:
    """Extract text from an Anthropic `document` block.

    Handles `source.type == "text"` and `source.type == "content"`. Base64
    PDFs are dropped because the chat template cannot render binary documents.
    """
    source = block.get("source")
    if not isinstance(source, dict):
        return ""
    source_type = source.get("type")
    if source_type == "text":
        data = source.get("data")
        return data if isinstance(data, str) else ""
    if source_type == "content":
        inner = source.get("content")
        if isinstance(inner, list):
            pieces: list[str] = []
            for inner_block in inner:
                if isinstance(inner_block, dict) and inner_block.get("type") == "text":
                    text = inner_block.get("text")
                    if isinstance(text, str):
                        pieces.append(text)
            return "\n".join(pieces)
    return ""


def anthropic_image_to_openai_chat(block: dict[str, Any]) -> dict[str, Any] | None:
    source = block.get("source")
    if not isinstance(source, dict):
        return None

    source_type = source.get("type")
    if source_type == "base64":
        mime_type = source.get("media_type") or source.get("mediaType")
        data = source.get("data")
        if is_image_mime_type(mime_type) and isinstance(data, str) and data:
            return openai_image_url_block(make_data_url(mime_type, data))
    if source_type == "url":
        url = source.get("url")
        if isinstance(url, str) and url:
            return openai_image_url_block(url)
    return None


def google_content_parts_to_openai_chat(parts: Any) -> str | list[dict[str, Any]]:
    if not isinstance(parts, list):
        return ""

    openai_parts: list[dict[str, Any]] = []
    for part in parts:
        if isinstance(part, str):
            openai_parts.append(openai_text_block(part))
            continue
        if not isinstance(part, dict):
            continue

        # Thought parts are reasoning_content, not user-visible content.
        if part.get("thought") is True:
            continue

        text = part.get("text")
        if isinstance(text, str):
            openai_parts.append(openai_text_block(text))
            continue

        image = google_part_to_openai_chat(part)
        if image:
            openai_parts.append(image)

    return openai_content_from_text_and_images(openai_parts)


def google_part_to_openai_chat(part: dict[str, Any]) -> dict[str, Any] | None:
    inline_data = part.get("inline_data") or part.get("inlineData")
    if isinstance(inline_data, dict):
        mime_type = inline_data.get("mime_type") or inline_data.get("mimeType")
        data = inline_data.get("data")
        if is_image_mime_type(mime_type) and isinstance(data, str) and data:
            return openai_image_url_block(make_data_url(mime_type, data))

    file_data = part.get("file_data") or part.get("fileData")
    if isinstance(file_data, dict):
        mime_type = file_data.get("mime_type") or file_data.get("mimeType")
        uri = file_data.get("file_uri") or file_data.get("fileUri")
        if is_image_mime_type(mime_type) and isinstance(uri, str) and uri:
            return openai_image_url_block(uri)

    return None

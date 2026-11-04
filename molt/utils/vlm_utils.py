# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Adapted from OpenRLHF (https://github.com/OpenRLHF/OpenRLHF),
# Copyright (c) OpenRLHF contributors, licensed under the Apache License, Version 2.0.

"""VLM utilities: image loading, media token ids, multimodal tensor merging."""

import base64
import io
import logging
import re
from typing import Any, Dict, List, Union

import torch
import torch.nn.functional as F
from PIL import Image

logger = logging.getLogger(__name__)


def media_token_ids(processor) -> set:
    """Image/video placeholder token ids, resolved in ONE place.

    A family that has no such token still answers, resolving it to ``<unk>``/``<pad>``
    rather than omitting it — an image-only checkpoint reports its video token as the unk
    id. Keeping that would make the truncation guard read ordinary ``<unk>`` text in a cut
    tail as a dropped image and throw the rollout away, so drop those.
    """
    objs = (processor, getattr(processor, "tokenizer", None))
    attrs = ("image_token_id", "video_token_id", "img_context_token_id", "video_context_token_id")
    ids = {getattr(obj, attr, None) for obj in objs for attr in attrs}
    ids -= {getattr(obj, attr, None) for obj in objs for attr in ("unk_token_id", "pad_token_id")}
    return {tid for tid in ids if isinstance(tid, int)}


def _pad_to_common_hw(tensors: List[torch.Tensor]) -> List[torch.Tensor]:
    """Right/bottom-pad a list of tensors so they share a common (H, W).

    Each tensor's last two dims are treated as spatial. Zero-padded. Used to
    stack/concat variable-resolution image patches into a single batch tensor.
    """
    max_h = max(int(t.shape[-2]) for t in tensors)
    max_w = max(int(t.shape[-1]) for t in tensors)
    return [F.pad(t, (0, max_w - int(t.shape[-1]), 0, max_h - int(t.shape[-2]))) for t in tensors]


def load_images(image_refs: Union[str, List[str], Image.Image, List[Any]]) -> List[Image.Image]:
    """Load PIL images from paths, URLs, base64 strings, raw bytes, or PIL objects.

    Invalid entries are skipped with a warning. Output is always RGB —
    Qwen3-style processors reject RGBA ("Unable to infer channel dimension
    format") or grayscale.
    """
    if image_refs is None:
        return []
    if not isinstance(image_refs, list):
        image_refs = [image_refs]

    pil_images = []
    for img in image_refs:
        try:
            if isinstance(img, Image.Image):
                loaded = img
            elif isinstance(img, bytes):
                loaded = Image.open(io.BytesIO(img))
            elif isinstance(img, dict):
                # HuggingFace datasets Image() feature serializes to
                # {"bytes": <png-bytes>, "path": <str|None>} on save_to_disk.
                if img.get("bytes") is not None:
                    loaded = Image.open(io.BytesIO(img["bytes"]))
                elif img.get("path"):
                    loaded = Image.open(img["path"])
                else:
                    logger.warning(f"Skipping image dict with no bytes/path: {img!r}")
                    continue
            elif isinstance(img, str):
                if img.startswith(("http://", "https://")):
                    import requests

                    loaded = Image.open(io.BytesIO(requests.get(img, timeout=30).content))
                elif img.startswith("file://"):
                    loaded = Image.open(img[len("file://") :])
                elif img.startswith("data:image") or (
                    len(img) > 256 and re.fullmatch(r"[A-Za-z0-9+/\n\r]+=*", img[:512])
                ):
                    raw = img.split(",", 1)[-1] if img.startswith("data:") else img
                    loaded = Image.open(io.BytesIO(base64.b64decode(raw)))
                else:
                    loaded = Image.open(img)
            else:
                logger.warning(f"Skipping unsupported image type: {type(img)}")
                continue
            if loaded.mode != "RGB":
                loaded = loaded.convert("RGB")
            pil_images.append(loaded)
        except Exception as e:
            logger.warning(f"Failed to load image {img!r}: {e}")
    return pil_images


def merge_mm_train_inputs(mm_train_inputs_list: list, device) -> Dict[str, torch.Tensor]:
    """Merge per-sample multimodal tensor dicts into one batched dict on *device*.

    Each ``mm_train_inputs_list`` element is a per-sample dict (or list of dicts,
    or None). Tensors are concatenated along dim=0; pixel_values is padded to a
    common HxW first when entries have ndim==4.
    """
    merged: Dict[str, list] = {}
    for item in mm_train_inputs_list:
        for mm_dict in item if isinstance(item, list) else [item]:
            if mm_dict is None:
                continue
            for key, val in mm_dict.items():
                merged.setdefault(key, []).append(val if isinstance(val, torch.Tensor) else torch.tensor(val))

    output = {}
    for key, values in merged.items():
        if key == "pixel_values" and all(torch.is_tensor(v) and v.ndim == 4 for v in values):
            values = _pad_to_common_hw(values)
        output[key] = torch.cat(values, dim=0).to(device)
    return output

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

import functools
from typing import List

import torch
import torch.nn.functional as F
from transformers import AutoTokenizer


def convert_to_torch_dtype(param_dtype: str) -> torch.dtype:
    """Map a param_dtype string ("bf16" / "fp16") to its torch.dtype."""
    mapping = {"bf16": torch.bfloat16, "fp16": torch.float16}
    if param_dtype not in mapping:
        raise ValueError(f"Invalid param_dtype: {param_dtype}")
    return mapping[param_dtype]


def get_strategy(args):
    from minebrew.trainer.fsdp import FsdpStrategy

    return FsdpStrategy(
        seed=args.train.seed,
        full_determinism=args.train.full_determinism_enable,
        micro_train_batch_size=args.train.micro_batch_size,
        train_batch_size=args.train.batch_size,
        args=args,
    )


@functools.cache
def load_config(pretrain: str):
    """The model's Hugging Face config. A config that cannot be read stops the run.

    AutoModel registers model types that transformers does not know (``qwen4_moe``) when its registry is
    imported, so it is imported first. Without it such a model would read as a dense text model.
    """
    import nemo_automodel._transformers.registry  # noqa: F401
    from transformers import AutoConfig

    return AutoConfig.from_pretrained(pretrain, trust_remote_code=True)


def is_vlm_model(pretrain: str) -> bool:
    """Whether the model has a vision tower: its config holds a ``vision_config``."""
    return hasattr(load_config(pretrain), "vision_config")


def get_tokenizer(pretrain, model, use_fast=True, language_model_only=False):
    is_vlm = not language_model_only and (getattr(model, "is_vlm", False) or is_vlm_model(pretrain))

    if is_vlm:
        from transformers import AutoProcessor

        # AutoProcessor wraps tokenizer + image_processor; downstream code
        # detects VLM via hasattr(tokenizer, "image_processor").
        tokenizer = AutoProcessor.from_pretrained(pretrain, trust_remote_code=True)
        # AutoProcessor doesn't delegate tokenizer attributes, so set them on
        # the inner tokenizer and mirror the essentials back.
        inner = tokenizer.tokenizer
        inner.padding_side = "left"
        if inner.pad_token is None:
            inner.pad_token = inner.eos_token
            inner.pad_token_id = inner.eos_token_id
        for attr in ("pad_token", "pad_token_id", "eos_token", "eos_token_id"):
            setattr(tokenizer, attr, getattr(inner, attr))
    else:
        tokenizer = AutoTokenizer.from_pretrained(pretrain, trust_remote_code=True, use_fast=use_fast)
        tokenizer.padding_side = "left"
        # NOTE: When enable vLLM, do not resize_token_embeddings, or the vocab size will mismatch with vLLM.
        # https://github.com/facebookresearch/llama-recipes/pull/196
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
            tokenizer.pad_token_id = tokenizer.eos_token_id

    if model is not None and tokenizer.pad_token_id is not None:
        model.config.pad_token_id = tokenizer.pad_token_id

    return tokenizer


def zero_pad_sequences(sequences: List[torch.Tensor], value: int = 0) -> torch.Tensor:
    """Pad each sequence on the right to the longest one, then stack them."""
    max_len = max(seq.size(-1) for seq in sequences)
    return torch.stack([F.pad(seq, (0, max_len - seq.size(-1)), value=value) for seq in sequences], dim=0)

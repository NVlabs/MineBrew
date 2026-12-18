# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import pytest
import torch.nn as nn

from minebrew.trainer.fsdp.packing import is_automodel_custom_model
from minebrew.trainer.models.base import _resolve_custom_backend_attn


def test_hf_checkpointing_mixin_does_not_mark_hf_model_as_custom():
    hf_mixin = type("HFCheckpointingMixin", (), {"__module__": "nemo_automodel.components.models.common"})
    hf_model = type("Qwen3ForCausalLM", (nn.Module,), {"__module__": "transformers.models.qwen3"})
    wrapped_model = type("Qwen3ForCausalLM", (hf_mixin, hf_model), {"__module__": hf_model.__module__})

    assert not is_automodel_custom_model(wrapped_model())


def test_packing_a_native_model_with_flash_attention_names_each_setting_that_packs_it():
    with pytest.raises(ValueError, match="or turn fsdp.packing_samples off") as refusal:
        _resolve_custom_backend_attn("flash_attention_2", packing_samples=True)

    for name in ("te", "tilelang"):  # each one packs, so the message names each
        assert _resolve_custom_backend_attn(name, packing_samples=True) == name
        assert f'"{name}"' in str(refusal.value)

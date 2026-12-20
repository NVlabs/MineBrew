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

import inspect
from contextlib import nullcontext
from importlib.util import find_spec
from pathlib import Path
from typing import Union

import torch
import torch.distributed as dist
import torch.nn as nn
import torch.nn.functional as F

from minebrew.trainer.fsdp.packing import (
    is_automodel_custom_model,
    pack_padded_batch,
    unpack_to_padded,
)
from minebrew.trainer.utils.utils import is_vlm_model, load_config

from .utils import (
    attach_nemo_moe_aux_loss,
    configure_nemo_moe_aux_loss,
    move_model_to_cpu_for_offload,
    resolve_ac_mode,
)


def _detect_moe_arch(pretrain: str) -> bool:
    """Lightweight MoE detection from HF config (no model load)."""
    cfg = load_config(pretrain)
    if any("Moe" in a or "MoE" in a for a in getattr(cfg, "architectures", None) or []):
        return True
    return any(
        isinstance(n := getattr(part, k, None), int) and n > 1
        for part in (cfg, getattr(cfg, "text_config", None))
        for k in ("num_experts", "n_routed_experts", "num_local_experts", "moe_num_experts")
    )


def _has_hf_flash_attn_2() -> bool:
    try:
        from transformers.utils import is_flash_attn_2_available

        return bool(is_flash_attn_2_available())
    except Exception:
        return find_spec("flash_attn") is not None


_HF_ATTN_IMPLEMENTATIONS = {"eager", "sdpa", "flash_attention_2", "flash_attention_3", "te"}
# "tilelang" drives AutoModel's DSA (DeepSeek-style sparse attention) TileLang
# kernels: the indexer + sparse MLA path for glm_moe_dsa / deepseek_v3.2. "flex" and "fa4" run the sparse
# attention (QSA) of Qwen3.8-Flash-Next and Qwen4.
_CUSTOM_ATTN_IMPLEMENTATIONS = {"te", "sdpa", "flex", "fa4", "tilelang"}
_ALL_ATTN_IMPLEMENTATIONS = _HF_ATTN_IMPLEMENTATIONS | _CUSTOM_ATTN_IMPLEMENTATIONS


def _validate_attn_implementation(attn_implementation: str) -> None:
    if attn_implementation not in _ALL_ATTN_IMPLEMENTATIONS:
        choices = ", ".join(sorted(_ALL_ATTN_IMPLEMENTATIONS))
        raise ValueError(f"Unsupported attention implementation {attn_implementation!r}; choose one of: {choices}")
    if attn_implementation == "te" and find_spec("transformer_engine") is None:
        raise ValueError("--fsdp.attn_implementation te requires transformer-engine to be installed.")


def _resolve_custom_backend_attn(attn_implementation: str, packing_samples: bool) -> str:
    if packing_samples:
        if attn_implementation == "te":
            return "te"
        if attn_implementation == "tilelang":
            # DSA (glm_moe_dsa / deepseek_v3.2) is THD-native: its sparse indexer
            # *requires* qkv_format='thd', which is exactly the packed layout.
            return "tilelang"
        if attn_implementation == "flash_attention_2":
            raise ValueError(
                'This model packs samples with fsdp.attn_implementation = "te", or "tilelang" if it uses DeepSeek '
                "sparse attention (DSA): set one, or turn fsdp.packing_samples off."
            )
        raise ValueError(
            "--fsdp.packing_samples supports only --fsdp.attn_implementation te, tilelang, or flash_attention_2."
        )

    if attn_implementation in _CUSTOM_ATTN_IMPLEMENTATIONS:
        return attn_implementation

    print(f"[Attn] AutoModel custom models do not use {attn_implementation}; using sdpa backend.")
    return "sdpa"


def _will_use_hf_model(pretrain: str, default: bool = True) -> bool:
    """True if this model would load through the plain HF transformers path.

    The AutoModel (NVIDIA-NeMo/Automodel) backend is the preferred path (native
    CP/EP/TP, custom MoE+EP parallelizer, TE fused attention). HF is a fallback for
    models with no registered native class and supports only text +
    flash_attention_2 + packing (no CP/EP/TP).
    """
    cfg = load_config(pretrain)
    try:
        from nemo_automodel._transformers.model_init import get_is_hf_model

        return get_is_hf_model(cfg, force_hf=False)
    except Exception:
        return default


def _class_source_supports_thd_packing(model_cls) -> bool:
    try:
        source_path = inspect.getsourcefile(model_cls)
    except (TypeError, OSError):
        return False
    if not source_path:
        return False
    try:
        source = Path(source_path).read_text(errors="ignore")
    except OSError:
        return False
    # THD packing is signalled by qkv_format='thd' plus per-sequence cu_seqlens.
    return "qkv_format" in source and "cu_seqlens" in source


def _automodel_arch_supports_thd_packing(pretrain: str) -> bool:
    """Return whether AutoModel's custom class consumes THD packing kwargs."""
    cfg = load_config(pretrain)
    try:
        from nemo_automodel._transformers.registry import ModelRegistry

        archs = getattr(cfg, "architectures", None) or []
        if not archs:
            return False
        # model_arch_name_to_cls is a _LazyArchMapping (no .get()). Use contains/getitem.
        _arch_map = ModelRegistry.model_arch_name_to_cls
        model_cls = _arch_map[archs[0]] if archs[0] in _arch_map else None
        return bool(model_cls) and _class_source_supports_thd_packing(model_cls)
    except Exception:
        return False


class _AttrDict(dict):
    """Dict output that also supports ``output.foo`` trainer access."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value


def _normalize_output(output):
    if isinstance(output, torch.Tensor):
        return _AttrDict(logits=output)
    if isinstance(output, dict) and not isinstance(output, _AttrDict):
        return _AttrDict(output)
    return output


def _first_token_id(config, *attr_names):
    """First integer token id among ``attr_names`` on the VLM config, else None.

    VLM families name the media placeholder id differently (image_token_id /
    image_token_index / img_context_token_id). Uses ``isinstance(int)`` (not
    truthiness) so a valid id of 0 is not skipped.
    """
    for name in attr_names:
        tid = getattr(config, name, None)
        if isinstance(tid, int):
            return tid
    return None


def _mtp_off_kwargs(pretrain: str) -> dict:
    """Return the ``from_pretrained`` config-override kwarg that disables the MTP head.

    The training actor never uses the multi-token-prediction head (rollout spec-decode
    loads its own copy in vLLM). AutoModel deep-merges nested config dicts, so
    ``text_config={...}`` patches just that field (same mechanism as the recipe yaml's
    ``text_config.mtp_num_hidden_layers: 0``). Returns ``{}`` when MTP is absent."""
    cfg = load_config(pretrain)
    text_config = getattr(cfg, "text_config", None)
    target = text_config if text_config is not None else cfg
    # MoE families name the MTP-depth config key differently (all keys tried below);
    # disable whichever the config enables. Needed even when a checkpoint declares MTP
    # modules but ships no MTP weights (building them would fail the weight load).
    disabled = {
        k: 0 for k in ("mtp_num_hidden_layers", "num_nextn_predict_layers", "num_mtp_modules") if getattr(target, k, 0)
    }
    if not disabled:
        return {}
    return {"text_config": disabled} if text_config is not None else disabled


def backend_options(fsdp) -> dict:
    """The kernel choices of ``[fsdp.backend]`` as a keyword argument of a model."""
    return {"backend": dict(fsdp.backend)}


class BaseModel(nn.Module):
    """Shared base for the RL model wrappers (``Actor`` and ``Critic``).

    Owns what they share: building the model via AutoModel's ``from_pretrained``
    (HF weights + per-arch TP plan + FSDP2 wrap + optional CP hooks / activation
    checkpointing), the input prep + model call (``_forward_backbone``), and the
    full-sequence restore. Subclasses add only their head's ``forward``: ``Actor``
    returns log-probs/entropy, ``Critic`` per-token values.
    """

    def __init__(
        self,
        pretrain: str,
        attn_implementation: str = "flash_attention_2",
        device_mesh=None,
        moe_mesh=None,
        distributed_config=None,
        moe_config=None,
        activation_checkpointing: Union[bool, str] = False,
        packing_samples: bool = False,
        temperature: float = 1.0,
        freeze_visual_encoder: bool = False,
        freeze_moe_router: bool = False,
        moe_aux_loss_coef: float = 0.0,
        backend: dict | None = None,
        language_model_only: bool = False,
        freeze: dict | None = None,
        routing_replay: bool = False,
    ) -> None:
        super().__init__()
        self.temperature = temperature
        self.packing_samples = packing_samples
        self.device_mesh = device_mesh
        # HybridEP all-gathers a [tokens, experts] routing map, so every rank in an EP
        # group must pack the same token count. Other dispatchers don't shape-collect.
        ep_dims = getattr(moe_mesh, "mesh_dim_names", ()) or ()
        self._ep_pad_group = (
            moe_mesh.get_group("ep")
            if "ep" in ep_dims
            and moe_mesh["ep"].size() > 1
            and str((backend or {}).get("dispatcher", "hybridep")).lower() == "hybridep"
            else None
        )
        mesh_dims = getattr(device_mesh, "mesh_dim_names", ()) or ()
        cp_mesh = device_mesh["cp"] if device_mesh is not None and "cp" in mesh_dims else None
        self.cp_size = cp_mesh.size() if cp_mesh is not None else 1

        is_moe = _detect_moe_arch(pretrain)
        ep_active = moe_mesh is not None
        if is_moe and not ep_active:
            raise ValueError("MoE models require --fsdp.ep_size > 1 in the AutoModel custom-only branch.")
        use_hf_model = _will_use_hf_model(pretrain)
        # EP dispatch is a nemo_automodel custom-path feature; HF has no equivalent. An
        # HF-fallback model under active EP would silently mis-shard experts / train on
        # wrong grads, so forbid it loudly. (TP/CP run on HF, so they aren't gated here.)
        if use_hf_model and ep_active:
            raise RuntimeError(
                f"{pretrain!r}: architecture not in nemo_automodel's ModelRegistry, so the trainer "
                "would fall back to HF transformers, which has no expert-parallel (EP) dispatch, but "
                "EP is active here (ep_size>1). The HF fallback is forbidden under EP. Use a checkpoint "
                "whose `architectures` is natively registered (e.g. omni3: NemotronH_Nano_Omni_Reasoning_V3, "
                "the official GA model, not a renamed alias), or run with ep_size=1."
            )
        if packing_samples:
            if not use_hf_model and not _automodel_arch_supports_thd_packing(pretrain):
                raise ValueError(
                    "AutoModel custom implementation for this architecture does not consume THD packing kwargs; "
                    "use --fsdp.attn_implementation te with a THD-capable custom model or disable packing."
                )
            # HF packing works only with FA2's varlen kernel: sdpa ignores the
            # cu_seq_lens kwargs and would silently fuse packed-row boundaries.
            if use_hf_model and (attn_implementation != "flash_attention_2" or not _has_hf_flash_attn_2()):
                raise ValueError(
                    "HF model packing requires --fsdp.attn_implementation flash_attention_2 with flash-attn installed. "
                    "Disable --fsdp.packing_samples or use FA2 (sdpa would silently fuse packed-batch boundaries)."
                )

        _validate_attn_implementation(attn_implementation)
        # fp32 master weights (including MoE): matches AutoModel's master-weight
        # contract (NVIDIA-NeMo/Automodel PR #2379). Load in fp32, let FSDP2's
        # MixedPrecisionPolicy(param_dtype=bf16) do bf16 fwd/bwd. A bf16 master
        # rounds away AdamW updates (~LR < bf16 ULP) at small LR, so the MoE never learns.
        torch_dtype = torch.float32
        self.is_vlm = not language_model_only and is_vlm_model(pretrain)

        if self.is_vlm:
            from nemo_automodel import NeMoAutoModelForImageTextToText as ModelCls
        else:
            from nemo_automodel import NeMoAutoModelForCausalLM as ModelCls

        # AutoModel owns attention selection (forces sdpa under CP, falls back
        # FA2->sdpa when a model lacks FA2). When no custom path matches (e.g. dense
        # Qwen3-8B) it uses HF transformers directly (fine for dense models, which
        # lack the MoE/EP/CP features anyway). Log once so MoE users notice a silent degrade.
        if use_hf_model and (not torch.distributed.is_initialized() or torch.distributed.get_rank() == 0):
            print(
                f"[AutoModel] WARNING: no native AutoModel implementation matched {pretrain!r} "
                "(architecture not in nemo_automodel ModelRegistry), falling back to HuggingFace "
                "transformers. The native path (custom MoE/EP parallelizer, selective activation "
                "checkpointing, TE attention) is OFF. For MoE / hybrid-SSM (Mamba) checkpoints this can "
                "silently degrade throughput AND break activation-checkpoint recompute determinism. "
                "Verify this checkpoint's `architectures` is registered if you expected the native path."
            )
        # AutoModel custom drives attention/MoE through a BackendConfig and hands
        # from_pretrained "sdpa": passing "te" would also fire AutoModel's own post-init
        # TE injection (auto_model.py) on top of the backend's. HF rejects the `backend`
        # kwarg, so we omit it there and pass attn_implementation through unchanged.
        attn_for_from_pretrained = attn_implementation
        backend_kwarg: dict = {}
        if not use_hf_model:
            from nemo_automodel.components.models.common.utils import BackendConfig

            backend_attn = _resolve_custom_backend_attn(attn_implementation, packing_samples)
            using_te = backend_attn == "te"
            # Disable TE fused RoPE everywhere: VLM mRoPE position tensors don't match
            # the simpler 4D rotary layout the fused kernel expects (first surfaced under
            # Qwen3.5-MoE CP; disabled unconditionally to keep RoPE correct on all paths).
            backend_cfg = {"attn": backend_attn, "rope_fusion": False}
            # Pin the MoE dispatcher: BackendConfig otherwise picks by whether deep_ep imports, which changes the
            # training path without a word. hybridep matches AutoModel and equals deepep on intra-node NVLink.
            backend_cfg["dispatcher"] = "hybridep"
            # Linear (GEMM) and experts kernels follow the attention choice: TE with TE attention, else torch.
            if not using_te:
                backend_cfg |= {"linear": "torch", "experts": "torch_mm"}
            # bf16 RMSNorm recomputes differently under activation checkpointing (CheckpointError) and
            # destabilizes the MoE gradient norm; fp32 matches AutoModel's reference recipes.
            backend_cfg["rms_norm"] = "torch_fp32"
            # BackendConfig defaults the router to the bf16 bulk dtype. A bf16 router drifts from vLLM's fp32
            # router, and the rollout log-probs with it.
            backend_cfg["gate_precision"] = "float32"
            backend_cfg |= backend or {}  # [fsdp.backend] wins: a model may want sdpa with TE linear layers
            attn_for_from_pretrained = "sdpa"
            backend_kwarg = {"backend": BackendConfig(**backend_cfg)}
            if not torch.distributed.is_initialized() or torch.distributed.get_rank() == 0:
                print(f"[Attn] AutoModel custom backend={backend_attn}; config attn_implementation=sdpa.")

        # AutoModel bundles device_mesh/moe_mesh/distributed_config/moe_config/AC into
        # a single DistributedSetup; wrap our pre-built meshes via MeshContext.from_meshes.
        from nemo_automodel.components.distributed.config import DistributedSetup
        from nemo_automodel.components.distributed.mesh import MeshContext

        # `activation_checkpointing` is the actor.gradient_checkpoint config value (str | bool).
        # Default "full" matches AutoModel's MoE/deepep recipes; pass "selective" for
        # TorchTitan per-op AC.
        ac_setting = resolve_ac_mode(activation_checkpointing)
        dist_setup = DistributedSetup(
            mesh_context=MeshContext.from_meshes(device_mesh, moe_mesh),
            strategy_config=distributed_config,
            moe_parallel_config=moe_config,
            activation_checkpointing=ac_setting,
        )
        self.model = ModelCls.from_pretrained(
            pretrain,
            trust_remote_code=True,
            torch_dtype=torch_dtype,
            attn_implementation=attn_for_from_pretrained,
            distributed_setup=dist_setup,
            use_liger_kernel=False,
            has_packed_sequence=packing_samples,
            force_hf=False,
            # AutoModel freezes a vision tower on its own only while no other selector is given, so say it. A
            # model whose config has no text-only switch (Muse Glimmer) builds its tower under
            # language_model_only too: no engine holds it there, so it is frozen and never sent.
            freeze_config=({"freeze_vision_tower": True} if freeze_visual_encoder or language_model_only else {})
            | (freeze or {})
            or None,
            **({"language_model_only": True} if language_model_only else {}),
            # Disable the MTP head via AutoModel's config-override deep-merge (see
            # _mtp_off_kwargs); no-op without MTP.
            **_mtp_off_kwargs(pretrain),
            **backend_kwarg,
        )
        self.model = move_model_to_cpu_for_offload(self.model, distributed_config)
        # from_pretrained may downgrade to HF even when custom was requested;
        # re-derive from the loaded class so the forward picks the right pack style.
        self._packing_style = "automodel" if is_automodel_custom_model(self.model) else "hf"
        configure_nemo_moe_aux_loss(self.model, moe_aux_loss_coef)
        if self.packing_samples:
            print("[Packing] Using AutoModel THD/TE packed path.")

        if routing_replay:
            # AutoModel gives a router a replay handle when its MoE config asks for one. The handle is read at
            # every forward, so one attached here does the same for every model family. Handles register in
            # the order they are made, which is layer order.
            from nemo_automodel.components.moe.router_replay import RouterReplay

            RouterReplay.clear_registry()
            for module in self.model.modules():
                if getattr(module, "router_replay", False) is None:
                    module.router_replay = RouterReplay()
            if not RouterReplay.instances():
                raise ValueError(f"actor.routing_replay: {pretrain} has no expert router that AutoModel can replay")

        # Optionally freeze the MoE router/gate to stabilize training. Match by
        # isinstance(Gate), NOT by name: the path varies by
        # arch and a `gate` name match would also catch the gated-MLP `gate_proj.weight`,
        # which is not a router. requires_grad=False drops it from the optimizer and refit.
        if freeze_moe_router:
            try:
                from nemo_automodel.components.moe.layers import Gate
            except ImportError:
                Gate = None
            n_frozen = 0
            if Gate is not None:
                for module in self.model.modules():
                    if isinstance(module, Gate):
                        for param in module.parameters(recurse=False):
                            param.requires_grad = False
                            n_frozen += 1
            if not torch.distributed.is_initialized() or torch.distributed.get_rank() == 0:
                print(f"[MoE] freeze_moe_router=True: froze {n_frozen} router param tensors")

        # https://github.com/huggingface/transformers/issues/26877
        # Use `model.generate(use_cache=True)` instead.
        self.model.config.use_cache = False

        if self.is_vlm:
            self._vlm_config = self.model.config
            # Resolve once at construction so forward() doesn't redo the attribute
            # fallback per microbatch (field names vary across VLM families).
            self._image_token_id = _first_token_id(
                self._vlm_config, "image_token_id", "image_token_index", "img_context_token_id"
            )
            self._video_token_id = _first_token_id(
                self._vlm_config, "video_token_id", "video_token_index", "video_context_token_id"
            )

    def _restore_full_sequence(self, t, *, cp_forward, batch, seqlen, indices):
        """Map a per-token tensor back onto the full ``[B, seqlen]`` axis.

        Inverts whichever seq-axis transform the forward applied (they are mutually
        exclusive): CP sharding under cp>1, or real-token packing under cp1. No-op
        when neither is active.
        """
        if cp_forward:
            # Differentiable all-gather of this rank's CP shard back to the caller's
            # [B, seqlen] coordinates via the sharder layout (narrow for round_robin,
            # reshape for THD input_row_shape). The trailing slice drops the
            # cp-multiple pad the forward added.
            return self._cp_sharder.gather_token_tensor(t, seq_dim=1, trim=True, fill=0.0)[:, :seqlen]
        if self.packing_samples:
            # cp1 packing: scatter the packed [1, total] rows back to padded [B, seqlen].
            return unpack_to_padded(t, indices, batch, seqlen)
        return t

    def _forward_backbone(
        self,
        sequences: torch.LongTensor,
        attention_mask: torch.Tensor,
        cp_context_stack,
        mm_inputs: dict,
        routed_experts: torch.Tensor | None = None,
        own_routing: bool = False,
    ):
        """Input prep (packing / VLM token-type ids / CP sharding) + model call.

        With ``routed_experts`` every router uses the rollout's experts. With ``own_routing`` too, the routers
        choose for themselves and ``output["routing_agreement"]`` says, by layer, for what share of this
        rank's tokens they chose the rollout's experts.

        Returns ``(output, rolled_sequences, cp_forward, indices, batch, seqlen)``:
        ``output`` is the normalized model output (``_AttrDict`` with ``logits`` and,
        for custom MoE, ``aux_loss``); the rest is the state ``_restore_full_sequence``
        needs to map a per-token tensor back onto the dense ``[B, seqlen]`` axis.
        ``Actor`` turns this into log-probs; ``Critic`` into per-token values.
        """
        batch, seqlen = sequences.size()
        attn_kwargs: dict = {}
        indices = None
        position_ids = None  # a padded VLM batch keeps None: the model builds its own
        pad_to_tokens = None
        cp_forward = False
        cp_ctx_factory = nullcontext
        cp_batch = None  # built in the packed or padded branch below; None => no CP sharding
        self._cp_sharder = None  # set below under CP; read by _restore_full_sequence
        if self.packing_samples and self.cp_size == 1:
            # cp1 real-token packing. CP is incompatible with packed sequences: cp>1
            # falls through to the padded branch, where the model-owned sharder
            # flattens the padded [B,S] batch to THD itself (from seq_lens).
            if self._ep_pad_group is not None:
                # Packed RL responses have rank-local token counts; grow them all to the
                # EP-group max so HybridEP's routing-map all-gather agrees on the shape.
                local_tokens = attention_mask.count_nonzero()
                dist.all_reduce(local_tokens, op=dist.ReduceOp.MAX, group=self._ep_pad_group)
                pad_to_tokens = int(local_tokens)
            sequences, position_ids, rolled_sequences, indices, attn_kwargs = pack_padded_batch(
                sequences, attention_mask, style=self._packing_style, pad_to_tokens=pad_to_tokens
            )
            forward_attention_mask = None
        else:
            # THD CP flattens the batch to one token stream and asserts it divides by
            # cp_size, so pad before anything derives from it: labels, VLM token-type ids,
            # positions must describe the same rows, using the pad id the sharder masks;
            # the restore trims the tail back off. round_robin pads the stream itself.
            if self.packing_samples and self.cp_size > 1:
                pad = -seqlen % self.cp_size
                if pad:
                    pad_id = getattr(getattr(self.model, "config", None), "pad_token_id", None) or 0
                    sequences = F.pad(sequences, (0, pad), value=pad_id)
                    attention_mask = F.pad(attention_mask, (0, pad))
            # https://github.com/OpenRLHF/OpenRLHF/issues/217
            rolled_sequences = torch.roll(sequences, shifts=-1, dims=1)
            forward_attention_mask = attention_mask

            if self.is_vlm:
                if mm_inputs:
                    image_token_id = self._image_token_id
                    video_token_id = self._video_token_id
                    if image_token_id is None:
                        raise AttributeError(
                            f"VLM config {type(self._vlm_config).__name__} missing image token id "
                            "(expected one of: image_token_id, image_token_index, img_context_token_id)"
                        )
                    token_type_ids = (sequences == image_token_id).to(torch.int32)
                    if video_token_id is not None:
                        token_type_ids[sequences == video_token_id] = 2
                    # Detect silent vision drop: pixel_values present but no image-context
                    # tokens -> text-only logits while the rollout used vision (policy mismatch).
                    if "pixel_values" in mm_inputs and not getattr(self, "_warned_no_image_tokens", False):
                        n_img = int(token_type_ids.eq(1).sum().item())
                        if n_img == 0:
                            import logging as _logging

                            _logging.getLogger(__name__).warning(
                                f"VLM forward: pixel_values present but no image-context tokens "
                                f"(id={image_token_id}) found in sequences; visual features will "
                                f"be dropped. Check that rollout sequences preserve the image "
                                f"placeholder (collapse / dedup may have removed them)."
                            )
                            self._warned_no_image_tokens = True
                    key = "mm_token_type_ids" if "image_grid_thw" in mm_inputs else "token_type_ids"
                    mm_inputs[key] = token_type_ids
            else:
                position_ids = attention_mask.long().cumsum(-1) - 1
                position_ids.masked_fill_(attention_mask == 0, 1)

            if self.cp_size > 1:
                # VLM + CP is model-owned: the model's `prepare_model_inputs_for_cp` hook
                # embeds + scatters vision and round-robin-shards the primary inside its own
                # forward; the sharder shards only the aux streams (labels/position_ids).
                # A VLM without the hook can't shard a vision sequence -> fail fast.
                if self.is_vlm:
                    if not hasattr(self.model, "prepare_model_inputs_for_cp"):
                        raise RuntimeError(
                            "VLM + CP requires the model's AutoModel CP hook "
                            "(prepare_model_inputs_for_cp); this model lacks it. Run with "
                            "cp_size=1 (use TP/EP for memory)."
                        )
                    # Fail fast when image-placeholder tokens are present but mm_inputs is empty
                    # (the session saved no image): get_rope_index would hit image_grid_thw=None
                    # and crash cryptically.
                    if not mm_inputs and self._image_token_id is not None:
                        n_img = int((sequences == self._image_token_id).sum().item())
                        if n_img:
                            raise RuntimeError(
                                f"A sample holds {n_img} image placeholder token(s) and no image: its session "
                                "saved none. An agent must send an image as an image part of a message, not as "
                                "a placeholder in the text."
                            )

                # One padded [B,S] batch for every CP model. round_robin (omni3/qwen3.6):
                # the sharder takes the aux streams and the model shards its own primary.
                # THD DSA (GLM): the sharder flattens [B,S] to [B*S] and contiguous-shards
                # from seq_lens, matching the recipe's fixed-length+padding CP.
                if self.packing_samples:
                    seq_lens = attention_mask.sum(-1, keepdim=True).to(torch.int32)
                    cp_batch = {
                        "input_ids": sequences,
                        "labels": rolled_sequences,
                        "position_ids": position_ids,
                        "seq_lens": seq_lens,
                        "seq_lens_padded": seq_lens.new_full(seq_lens.shape, sequences.size(1)),
                        "qkv_format": "thd",
                    }
                else:
                    cp_batch = {
                        "input_ids": sequences,
                        "attention_mask": attention_mask,
                        "labels": rolled_sequences,
                        **mm_inputs,
                    }

        # One model-owned sharder for every CP model: the padded [B,S] cp_batch built
        # above (round_robin attention_mask, or THD DSA seq_lens) is sharded here; the
        # gather in `_restore_full_sequence` inverts the layout back to [B,S].
        if cp_batch is not None:
            from nemo_automodel.components.distributed.context_parallel import ContextParallelSharder
            from nemo_automodel.components.utils.model_utils import filter_forward_kwargs

            self._cp_sharder = ContextParallelSharder(
                self.model,
                self.device_mesh,
                cp_batch,
                invoke_pre_embed=True,
                padding_token_id=getattr(getattr(self.model, "config", None), "pad_token_id", None) or 0,
            )
            cp_ctx_factory, cp_batch = self._cp_sharder.shard(cp_batch)
            position_ids = cp_batch.pop("position_ids", None)
            # The sharder pads `labels` with -100, which trips the CUDA gather bounds-check
            # when the trainer reuses them as log_probs_from_logits targets; clamp to a valid id
            # (trimmed after the gather anyway). IN-PLACE: the CP context shards this tensor
            # at context entry, so a copy would stay full-length and silently misalign.
            rolled_sequences = cp_batch.pop("labels").clamp_min_(0)
            forward_attention_mask = cp_batch.pop("attention_mask", None)
            sequences = cp_batch.pop("input_ids")
            # Residual = THD/media kwargs the sharder/hook produced (cu_seqlens, qkv_format,
            # _glm_dsa_cp_group, a nulled mm_token_type_ids, ...); keep only real forward
            # kwargs, matching AutoModel's recipe (filter_forward_kwargs before model(**batch)).
            mm_inputs = filter_forward_kwargs(self.model, cp_batch)
            cp_forward = True

        # No forward-level torch.autocast: FSDP2's MixedPrecisionPolicy already
        # casts managed params to bf16 for the forward, and an extra autocast would
        # force the fp32-kept MoE gate (gate_precision float32) into bf16. Its
        # degraded scores flip top-k routing vs the engine's fp32 router and inflate
        # vllm_kl on routing-sensitive MoE checkpoints.
        forward_ctx = cp_ctx_factory()
        if cp_context_stack is not None and cp_forward:
            # AutoModel CP train context installs backward hooks, so training
            # code keeps it alive until loss.backward() completes.
            cp_context_stack.enter_context(forward_ctx)
            forward_ctx = nullcontext()

        routing_ctx = nullcontext()
        if routed_experts is not None:
            from nemo_automodel.components.moe.router_replay import RouterReplay

            rollout_rows, padding = self._local_routed_experts(routed_experts.to(sequences.device))
            if own_routing:
                routing_ctx = RouterReplay.record()
            elif cp_context_stack is not None:
                # Activation checkpointing runs the routers again in backward, and they must replay then too.
                cp_context_stack.enter_context(RouterReplay.replay(rollout_rows))
            else:
                routing_ctx = RouterReplay.replay(rollout_rows)

        with forward_ctx, routing_ctx:
            # Always pass sequences as keyword `input_ids`: some VLM forwards
            # declare `pixel_values` first positional, so a bare positional would
            # collide with it. Under CP the model embeds/scatters/shards input_ids
            # in its own forward (no caller-side pre-embed).
            output = self.model(
                attention_mask=forward_attention_mask,
                position_ids=position_ids,
                input_ids=sequences,
                **attn_kwargs,
                **mm_inputs,
            )
        # AutoModel's custom MoE/LLM models (e.g. Qwen3MoeForCausalLM) return a
        # raw logits Tensor; HF returns a ModelOutput with `.logits`. Normalize.
        output = _normalize_output(output)
        output = attach_nemo_moe_aux_loss(output, self.model)
        if routed_experts is not None and own_routing:
            same = torch.stack(
                [
                    (own.sort(-1).values == rollout.sort(-1).values).all(-1)
                    for own, rollout in zip(RouterReplay.collect(), rollout_rows, strict=True)
                ],
                dim=1,
            )  # [tokens, layers]
            output["routing_agreement"] = same[~padding].float().mean(0)
        return output, rolled_sequences, cp_forward, indices, batch, seqlen

    def _local_routed_experts(self, routed_experts: torch.Tensor) -> tuple[list[torch.Tensor], torch.Tensor]:
        """The rollout's experts for the tokens this rank runs: one ``[tokens, experts]`` tensor a router, in
        the order the routers see the tokens, and which of the tokens are padding.

        ``routed_experts`` is ``[B, layers, experts, S]`` for the whole batch. Padding has no row, in the batch
        and where context parallel pads the sequence. It gets the first experts: nothing reads a padding token.
        """
        from nemo_automodel.components.moe.router_replay import RouterReplay

        rows = routed_experts.permute(0, 3, 1, 2)  # [B, S, layers, experts]
        if self._cp_sharder is not None:
            rows = self._cp_sharder.shard_token_tensor(rows, seq_dim=1, fill=0)
        rows = rows.reshape(-1, *rows.shape[-2:]).long()  # [tokens, layers, experts]
        routers = len(RouterReplay.instances())
        if rows.shape[1] != routers:
            raise ValueError(
                f"the engines returned experts for {rows.shape[1]} layers and the model has {routers} expert routers"
            )
        padding = (rows == 0).all(-1).all(-1)  # a real row holds distinct experts
        rows[padding] = torch.arange(rows.shape[-1], device=rows.device)
        return list(rows.unbind(1)), padding

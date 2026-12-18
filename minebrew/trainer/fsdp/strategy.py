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

import math
import os
from datetime import timedelta

import torch
import torch.distributed as dist
import torch.nn as nn
import torch.optim as optim
import transformers
from torch.distributed.fsdp import CPUOffloadPolicy, FSDPModule, MixedPrecisionPolicy
from torch.distributed.tensor import DTensor
from torchdata.stateful_dataloader import StatefulDataLoader
from transformers.optimization import get_scheduler

from minebrew.trainer.fsdp.checkpoint import CheckpointManager
from minebrew.trainer.fsdp.optimizer_offload import CpuOptimizerOffloader, local_shard
from minebrew.trainer.models.utils import resolve_ac_mode
from minebrew.trainer.utils.utils import convert_to_torch_dtype


def _get_actor_cls():
    """Lazy import to avoid circular dep: minebrew.trainer.models.actor imports from this package."""
    from minebrew.trainer.models import Actor

    return Actor


class FsdpStrategy:
    """FSDP2 + TP/CP/SP/EP backend using NeMo AutoModel.

    The model is built/parallelized via ``NeMoAutoModelForCausalLM.from_pretrained``
    inside ``Actor``; this strategy handles distributed setup, optimizer/scheduler
    construction, the train-step, collectives, and checkpointing.
    """

    def __init__(
        self,
        seed: int = 42,
        full_determinism: bool = False,
        micro_train_batch_size: int = 1,
        train_batch_size: int = 1,
        args=None,
    ) -> None:
        self.args = args
        self.train_batch_size = train_batch_size
        self.micro_train_batch_size = micro_train_batch_size
        self.seed = seed
        self.full_determinism = full_determinism

        fsdp = args.fsdp
        self.tp_size = fsdp.tp_size
        self.cp_size = fsdp.cp_size
        self.ep_size = fsdp.ep_size
        self.param_dtype = fsdp.param_dtype
        # CPU-offload level (--fsdp.offload): none / optimizer / full. 'full' (FSDP2
        # CPUOffloadPolicy) streams params to CPU and the optimizer follows;
        # 'optimizer' keeps params on GPU and runs only the AdamW step on CPU
        # (MoE-safe; see optimizer_offload.py).
        offload = fsdp.offload
        self.cpu_offload = offload == "full"
        self.offload_optimizer = offload == "optimizer"
        self._optimizer_offloader = CpuOptimizerOffloader() if self.offload_optimizer else None
        # SP off by default (opt in via --fsdp.sequence_parallel); avoids the
        # _NormPartial 2D TP+FSDP weight-load hang on the HF-fallback path.
        self.sequence_parallel = fsdp.sequence_parallel

        self.world_size: int = 1
        self.device_mesh = None
        self.moe_mesh = None
        self.dp_size = 1
        self.dp_cp_size = 1
        self.accumulated_gradient: int = 1
        self._last_grad_norm: float = 0.0
        self._max_norm: float | None = None
        # On-disk checkpoint I/O lives in CheckpointManager; the save_*/load_*
        # methods below delegate to it.
        self.checkpoint = CheckpointManager(self)

    def _get_automodel_mesh(self, name: str):
        if self.device_mesh is None:
            return None

        from nemo_automodel.components.distributed.mesh_utils import get_flat_mesh

        return get_flat_mesh(self.device_mesh, name)

    def _get_automodel_group(self, name: str):
        mesh = self._get_automodel_mesh(name)
        return mesh.get_group() if mesh is not None else None

    def _get_dp_group(self, include_cp: bool = False):
        name = "dp_cp" if include_cp and self.cp_size > 1 else "dp"
        return self._get_automodel_group(name)

    def _get_dp_group_size(self, include_cp: bool = False) -> int:
        group = self._get_dp_group(include_cp=include_cp)
        if group is None:
            return dist.get_world_size() if dist.is_initialized() else 1
        return dist.get_world_size(group=group)

    def _get_automodel_rank(self, name: str) -> int:
        mesh = self._get_automodel_mesh(name)
        return mesh.get_local_rank() if mesh is not None else 0

    def _get_dp_rank(self, include_cp: bool = False) -> int:
        if include_cp and self.cp_size > 1:
            return self._get_automodel_rank("dp_cp")
        return self._get_automodel_rank("dp")

    def setup_distributed(self, timeout: timedelta = timedelta(minutes=30)) -> None:
        if self.full_determinism:
            transformers.enable_full_determinism(self.seed)
        else:
            transformers.set_seed(self.seed)

        torch.cuda.set_device(int(os.environ["LOCAL_RANK"]))

        backend = "cuda:nccl,cpu:gloo" if self.cpu_offload else "nccl"
        dist.init_process_group(backend=backend, timeout=timeout)

        self.world_size = dist.get_world_size()
        if self.world_size == 1 and self.cpu_offload:
            raise NotImplementedError(
                "CPU offload is not supported by AutoModel/FSDP2 on a single rank; "
                "set --fsdp.offload to none/optimizer or launch with more than one rank."
            )

        from nemo_automodel.components.distributed.config import FSDP2Config, MoEParallelizerConfig
        from nemo_automodel.components.distributed.mesh import ParallelismSizes
        from nemo_automodel.components.distributed.mesh_utils import _create_device_meshes

        # Allow actor/ref TP embedding calls to reuse equivalent vocab masks.
        if self.tp_size > 1:
            try:
                from torch.distributed.tensor._ops import _mask_buffer
            except ImportError:
                _mask_buffer = None
            if _mask_buffer is not None and not getattr(_mask_buffer.MaskBuffer, "_orlhf_patched", False):

                def _safe_materialize(self, mask):
                    self.data = mask
                    self.refcount += 1

                _mask_buffer.MaskBuffer.materialize_mask = _safe_materialize
                _mask_buffer.MaskBuffer._orlhf_patched = True

        # Params/forward in the requested dtype, reduce-scatter in fp32. Module
        # outputs are not forced to fp32.
        mp_policy = MixedPrecisionPolicy(
            param_dtype=convert_to_torch_dtype(self.param_dtype),
            reduce_dtype=torch.float32,
            cast_forward_inputs=True,
        )
        # Public attribute `strategy.distributed_config`, forwarded to from_pretrained.
        # Activation checkpointing MUST be set here via FSDP2Config for dense / EP=1 /
        # HF-fallback models: the from_pretrained(activation_checkpointing=) kwarg only
        # reaches the ep_size>1 MoE parallelizer, so otherwise those models train with
        # no AC and OOM on long sequences. Source of truth: --actor.gradient_checkpoint.
        activation_checkpointing = resolve_ac_mode(self.args.actor.gradient_checkpoint)
        self.distributed_config = FSDP2Config(
            sequence_parallel=self.sequence_parallel,
            mp_policy=mp_policy,
            offload_policy=CPUOffloadPolicy(pin_memory=False) if self.cpu_offload else None,
            activation_checkpointing=activation_checkpointing,
        )
        # MoE parallelization config, required when ep_size > 1.
        # ignore_router_for_ac=True → selective AC that saves the router projection so
        # the topk routing is NOT recomputed in backward; otherwise a near-tie token
        # re-routes on recompute → per-expert counts shift → grouped-GEMM shapes drift
        # ±1 → CheckpointError.
        # fsdp.moe_reshard_after_forward: free the all-gathered
        # experts after forward and re-gather in backward (one extra all-gather for a
        # lower activation peak). Default OFF (bit-identical); opt in for memory-bound
        # runs (e.g. 32K/CP8). Smoke-test under deepep+AC: the re-gather must not
        # perturb the AC recompute and logprobs_diff must stay 0.
        self.moe_config = (
            MoEParallelizerConfig(
                mp_policy=mp_policy,
                ignore_router_for_ac=True,
                reshard_after_forward=self.args.fsdp.moe_reshard_after_forward,
            )
            if self.ep_size > 1
            else None
        )

        # _create_device_meshes takes per-dim sizes via ParallelismSizes (dp inferred)
        # and returns (device_mesh, moe_mesh). Mirrors MeshContext.build (mesh.py).
        self.device_mesh, self.moe_mesh = _create_device_meshes(
            self.distributed_config,
            ParallelismSizes(
                tp_size=self.tp_size,
                pp_size=1,  # the trainers are not pipeline parallel
                cp_size=self.cp_size,
                ep_size=self.ep_size,
            ),
            world_size=self.world_size,
        )

        # init_device_mesh's sub-process-groups (CP all-to-all, EP reduce-scatter)
        # inherit NCCL's 600s watchdog, not the longer `timeout` we pass for the world
        # group. On the compile-bound cold first step a cross-node collective can
        # approach 600s and trip the watchdog → SIGABRT. Raise every sub-group's
        # timeout to the world value so a slow-but-progressing step waits, not aborts.
        from torch.distributed.distributed_c10d import _set_pg_timeout

        _seen_pg = set()
        for _mesh in (self.device_mesh, self.moe_mesh):
            if _mesh is None:
                continue
            for _pg in _mesh.get_all_groups():
                if _pg is not None and id(_pg) not in _seen_pg:
                    _seen_pg.add(id(_pg))
                    _set_pg_timeout(timeout, _pg)

        # Mesh exposes flat "dp" for data loading and "dp_cp" for FSDP reduce-scatter.
        # Grad accumulation is DP-only; CP ranks share samples and split sequence work.
        dp_size = self._get_dp_group_size(include_cp=False)
        self.dp_cp_size = self._get_dp_group_size(include_cp=True)
        if self.args.train.dynamic_batch_enable:
            self.accumulated_gradient = 1
        else:
            batch_per_step = self.micro_train_batch_size * dp_size
            accum_steps, remainder = divmod(self.train_batch_size, batch_per_step)
            if accum_steps < 1 or remainder != 0:
                raise ValueError(
                    "Invalid batch config for AutoModel/FSDP2: require "
                    "`train.batch_size = train.micro_batch_size * dp_size * grad_accum_steps` "
                    f"(got train.batch_size={self.train_batch_size}, "
                    f"train.micro_batch_size={self.micro_train_batch_size}, dp_size={dp_size})."
                )
            self.accumulated_gradient = accum_steps
        self.dp_size = dp_size
        self.print(
            f"[FSDP] world={self.world_size} dp={self.dp_size} cp={self.cp_size} tp={self.tp_size} "
            f"ep={self.ep_size} dp_cp={self.dp_cp_size} grad_accum={self.accumulated_gradient}"
        )

    def prepare(self, arg):
        if isinstance(arg, tuple):
            assert len(arg) == 2, f"prepare() tuple must be (model, cfg); got len={len(arg)}"
            model, cfg = arg
            return self._init_train_model(model, cfg)
        # Eval/reference models need no optimizer or scheduler: pass through.
        return arg

    def _init_train_model(self, model, cfg: dict):
        train_model = self._unwrap_model(model)
        params = [p for p in train_model.parameters() if p.requires_grad]
        if not params:
            raise ValueError("Cannot build optimizer: model has no trainable parameters")

        kind = cfg["optim"]
        adam = cfg["adam"]
        if kind == "muon":
            if self.offload_optimizer:
                raise NotImplementedError(
                    "--fsdp.offload optimizer supports AdamW only; Muon's Newton-Schulz "
                    'iterations are impractical on CPU. Set optim = "adam" under [actor] and [critic], or '
                    "--fsdp.offload none."
                )
            from minebrew.trainer.fsdp.muon import build_automodel_muon_optimizer

            optimizer = build_automodel_muon_optimizer(train_model, cfg["muon"], adam, self.device_mesh)
        elif kind == "adam":
            optimizer = torch.optim.AdamW(
                params,
                lr=adam["lr"],
                betas=tuple(adam["betas"]),
                eps=adam["eps"],
                weight_decay=adam["weight_decay"],
                foreach=False,
                fused=False,
            )
        else:
            raise ValueError(f"Unsupported optimizer: {kind}")
        self._max_norm = cfg["max_norm"]

        scheduler_steps = cfg["scheduler_steps"]
        scheduler_name = cfg["lr_scheduler"]
        scheduler = get_scheduler(
            scheduler_name,
            optimizer,
            num_warmup_steps=math.ceil(scheduler_steps * cfg["lr_warmup_ratio"]),
            num_training_steps=scheduler_steps,
            # min_lr_rate is only a valid kwarg for *_with_min_lr schedules; linear/constant/cosine reject it.
            scheduler_specific_kwargs={"min_lr_rate": cfg["min_lr_ratio"]} if "min_lr" in scheduler_name else None,
        )
        return model, optimizer, scheduler

    @staticmethod
    def _set_fsdp_backward_sync(model: nn.Module, sync: bool) -> None:
        fsdp_modules = [module for module in model.modules() if isinstance(module, FSDPModule)]
        if not fsdp_modules:
            return
        # Set the flags on EVERY FSDP root, not just the first: with the DeepEP MoE
        # dispatcher (EP>1) the experts are a SEPARATE FSDP root from the backbone, so
        # flagging only fsdp_modules[0] left the experts syncing every microbatch out
        # of step with the deferred dense root. Expert grads went effectively
        # unreduced across the accumulation window, inflating grad-norm by ~grad_acc×.
        for fsdp_module in fsdp_modules:
            fsdp_module.set_is_last_backward(sync)
            fsdp_module.set_reshard_after_backward(sync)
            fsdp_module.set_requires_gradient_sync(sync)

    def backward(self, loss: torch.Tensor, model: nn.Module, sync_gradients: bool) -> None:
        unwrapped = self._unwrap_model(model)
        # Context-parallel gradient: the trainer gathers per-token logprobs with the AutoModel
        # sharder's gather_token_tensor, whose differentiable all-gather SUMS the gradient
        # across CP (local grad = cp_size× the single replicated-loss grad, see AutoModel's
        # cp-sharder token-verb functional test). FSDP then mean-reduces param grads over
        # dp_cp (÷cp_size), so the gather-sum and the FSDP-mean cancel and the main-loss
        # gradient is already correct: NO explicit cp_size multiply. (The MoE aux loss
        # below is per-shard WITHOUT a gather, so it still carries the cp_size factor.)
        self._set_fsdp_backward_sync(unwrapped, sync_gradients)
        if self.moe_mesh is not None:
            from nemo_automodel.components.moe.megatron.moe_utils import MoEAuxLossAutoScaler

            # Scale the aux gradient by the SAME factor the main loss backward
            # gets (AutoModel's convention: main_loss_backward_scale must equal
            # the main-loss multiplier). Under CP each gate sees only its local
            # sequence shard, so summing the disjoint per-shard aux across CP
            # ranks reconstructs the full-batch aux, but FSDP mean-reduces param
            # grads over dp_cp, dividing by cp again. So without the cp_size factor
            # the load-balance gradient is cp_size× too weak (the main loss gets its
            # matching cp_size from the gather-sum backward above; AutoModel sets this
            # to dp_cp_size for the identical reason). The 1/accum averages the per-microbatch aux over
            # the optimizer-step window. Net: coef * mean(aux), cluster-invariant.
            MoEAuxLossAutoScaler.main_loss_backward_scale = torch.tensor(
                self.cp_size / max(1, self.accumulated_gradient),
                device=loss.device,
            )
        loss.backward()

    def optimizer_step(
        self,
        optimizer: optim.Optimizer,
        model: nn.Module,
        scheduler,
        name: str = "model",
    ) -> None:
        model = self._unwrap_model(model)
        params = [p for p in model.parameters() if p.grad is not None]
        self._last_grad_norm = 0.0
        # Clip/scale only when there are grads; the optimizer tail runs either way.
        if params:
            self._maybe_debug_grad_stats(model, name)
            max_norm = self._max_norm
            clip_norm = max_norm if max_norm and max_norm > 0 else None
            if clip_norm is not None or self.moe_mesh is not None:
                from nemo_automodel.components.training.utils import scale_grads_and_clip_grad_norm

                self._last_grad_norm = float(
                    scale_grads_and_clip_grad_norm(
                        clip_norm,
                        [model],
                        pp_enabled=False,
                        device_mesh=self.device_mesh,
                        moe_mesh=self.moe_mesh,
                        ep_axis_name=(
                            "ep" if self.moe_mesh is not None and "ep" in self.moe_mesh.mesh_dim_names else None
                        ),
                        foreach=False,
                        num_label_tokens=None,
                        dp_group_size=self.dp_cp_size,
                    )
                )
        if self._optimizer_offloader is not None:
            self._optimizer_offloader.step(optimizer, params)  # CPU AdamW (params stay on GPU)
        else:
            optimizer.step()
        if scheduler is not None:
            scheduler.step()
        optimizer.zero_grad(set_to_none=True)

    def offload_moments_to_cpu(self, optimizer: optim.Optimizer) -> None:
        """Page the Adam moments back to CPU after a checkpoint resume (DCP restores
        them onto the model param's GPU device). No-op unless the optimizer is
        CPU-offloaded."""
        if self._optimizer_offloader is not None:
            self._optimizer_offloader.moments_to_cpu(optimizer)

    def sync_replicated_grads(self, params) -> None:
        """Mean-all-reduce gradients of replicated (non-FSDP-wrapped) params over the
        data-parallel(+CP) group.

        FSDP2 only reduces grads of params inside its wrapped modules; a module added
        after wrapping (e.g. the critic's scalar value head) is replicated with a local
        grad per rank, so it must be averaged over the same ``dp_cp`` group FSDP uses.
        Call right before ``optimizer_step``. Assumes a flat DP mesh (no HSDP/
        ``dp_replicate``); if HSDP is added, ``dp_cp`` must still span the full
        replicate × shard × cp set.
        """
        group = self._get_dp_group(include_cp=True)
        if group is None:
            return
        world = dist.get_world_size(group=group)
        if world == 1:
            return
        for p in params:
            if p.grad is None:
                continue
            grad = local_shard(p.grad)
            dist.all_reduce(grad, op=dist.ReduceOp.SUM, group=group)
            grad.div_(world)

    def get_grad_norm(self) -> float:
        return self._last_grad_norm

    def _maybe_debug_grad_stats(self, model: nn.Module, optim_name: str) -> None:
        debug = self.args.debug
        if not debug.grad_stats:
            return

        rank = dist.get_rank() if dist.is_initialized() else 0
        top_k = debug.grad_stats_topk
        patterns = debug.grad_stats_filter
        rows = []
        nonfinite_tensors = 0
        total_tensors = 0
        total_elems = 0
        nonfinite_elems = 0
        total_sum_sq = 0.0

        for param_name, param in model.named_parameters():
            grad = param.grad
            if grad is None:
                continue
            if patterns and not any(pattern in param_name for pattern in patterns):
                continue
            total_tensors += 1
            local_grad = local_shard(grad).detach()
            total_elems += local_grad.numel()
            finite = torch.isfinite(local_grad)
            bad = local_grad.numel() - int(finite.sum().item())
            nonfinite_elems += bad
            if bad:
                nonfinite_tensors += 1
            finite_grad = torch.where(finite, local_grad, torch.zeros_like(local_grad)).double()
            local_sum_sq = finite_grad.pow(2).sum().item()
            total_sum_sq += local_sum_sq
            local_norm = math.sqrt(local_sum_sq)
            local_max = finite_grad.abs().max().item() if finite_grad.numel() else 0.0
            placement = tuple(str(p) for p in grad.placements) if isinstance(grad, DTensor) else ("local",)
            rows.append((local_norm, local_max, bad, param_name, placement, tuple(local_grad.shape)))

        rows.sort(key=lambda item: item[0], reverse=True)
        header = (
            f"[FSDPGradDebug][rank={rank}][{optim_name}] tensors={total_tensors} "
            f"nonfinite_tensors={nonfinite_tensors} elems={total_elems} nonfinite_elems={nonfinite_elems} "
            f"local_norm64={math.sqrt(total_sum_sq):.6e}"
        )
        print(header, flush=True)
        for local_norm, local_max, bad, param_name, placement, shape in rows[:top_k]:
            print(
                f"[FSDPGradDebug][rank={rank}][{optim_name}] "
                f"norm={local_norm:.6e} max={local_max:.6e} bad={bad} "
                f"shape={shape} placement={placement} name={param_name}",
                flush=True,
            )

    def global_token_count(self, mask: torch.Tensor) -> torch.Tensor:
        """All-reduce ``mask.sum()`` across the data-parallel data mesh.

        For CP, call this before ``make_cp_batch_and_ctx`` while each CP rank
        still sees the full local sequence. Token denominators are reduced over
        DP only because CP ranks share samples.
        """
        local = mask if mask.ndim == 0 else mask.sum()
        device = torch.device("cuda", torch.cuda.current_device()) if torch.cuda.is_available() else local.device
        local = local.to(dtype=torch.float32, device=device)
        dp_group = self._get_dp_group(include_cp=False)
        if dist.is_initialized() and dp_group is not None:
            dist.all_reduce(local, op=dist.ReduceOp.SUM, group=dp_group)
        return local

    def compute_perf_metrics(
        self, mfu, local_seq_count: float, local_token_sum: float, seconds: float, prefix: str = "perf/"
    ) -> dict:
        """Peak memory + training MFU/throughput for one optimization phase.

        MFU is delegated to AutoModel's ``AutoMFU`` over the GLOBAL batch and ALL GPUs
        (parallelism-invariant); ``mfu`` is the caller's ``AutoMFU`` (None -> memory
        only). ``prefix`` namespaces keys so colocated actor/critic report separately
        instead of overwriting on the last-wins status merge.
        """
        metrics = {}
        if torch.cuda.is_available():
            dev = torch.cuda.current_device()
            metrics[f"{prefix}gpu_mem_peak_gb"] = torch.cuda.max_memory_allocated(dev) / 1024**3
            metrics[f"{prefix}gpu_mem_reserved_gb"] = torch.cuda.max_memory_reserved(dev) / 1024**3
        if mfu is None or seconds <= 0.0:
            return metrics

        # Step time = slowest rank's; reduce to max so MFU is identical on every rank.
        seconds = self.all_reduce(seconds, op="max")
        global_tokens = float(self.global_token_count(torch.tensor(local_token_sum)))
        global_seqs = float(self.global_token_count(torch.tensor(local_seq_count)))
        if global_seqs >= 1:
            mfu_pct = mfu((round(global_seqs), round(global_tokens / global_seqs)), seconds, self.world_size)
            if mfu_pct is not None:
                metrics[f"{prefix}mfu"] = mfu_pct
                metrics[f"{prefix}train_tokens_per_sec"] = global_tokens / seconds
        return metrics

    def setup_dataloader(
        self,
        replay_buffer,
        batch_size: int,
        shuffle: bool = True,
        collate_fn=None,
    ):
        return StatefulDataLoader(
            replay_buffer,
            batch_size=batch_size,
            drop_last=True,
            shuffle=shuffle,
            collate_fn=collate_fn,
        )

    def all_reduce(self, data, op: str = "mean"):
        if isinstance(data, dict):
            return {k: self.all_reduce(v, op) for k, v in data.items()}
        if not torch.is_tensor(data):
            data = torch.tensor(data, device=torch.cuda.current_device(), dtype=torch.float32)
        else:
            data = data.detach().clone().to(torch.cuda.current_device())
        # "mean" reduces with SUM then divides by world_size below.
        reduce_op = {"mean": dist.ReduceOp.SUM, "sum": dist.ReduceOp.SUM, "max": dist.ReduceOp.MAX}[op]
        dist.all_reduce(data, op=reduce_op)
        if op == "mean":
            data = data / dist.get_world_size()
        return data.item() if data.ndim == 0 else data

    def print(self, *msg):
        if self.is_rank_0():
            print(*msg)

    def is_rank_0(self) -> bool:
        return (not dist.is_initialized()) or dist.get_rank() == 0

    def _unwrap_model(self, model) -> nn.Module:
        return model.model if isinstance(model, _get_actor_cls()) else model

    # On-disk checkpoint I/O lives in CheckpointManager; these thin wrappers preserve
    # the strategy.save_*/load_* surface trainers and CLIs call.

    def save_model(self, model: nn.Module, tokenizer, output_dir: str) -> None:
        self.checkpoint.save_model(model, tokenizer, output_dir)

    def save_ckpt(
        self,
        model: nn.Module,
        ckpt_path: str,
        tag: str,
        max_num: int,
        max_mem: int,
        client_states=None,
        **kwargs,
    ) -> None:
        self.checkpoint.save_ckpt(
            model, ckpt_path, tag, max_num=max_num, max_mem=max_mem, client_states=client_states, **kwargs
        )

    def prune_checkpoints(self, ckpt_path: str, keep_tag: str, max_num: int, max_mem: float = 0) -> None:
        """Retain at most ``max_num`` versioned subdirs under ``ckpt_path`` (rank-0 only).
        Gives the HF-export dir the same recency-based retention that ``save_ckpt`` applies
        to DCP checkpoints: ``save_model`` alone never prunes. ``keep_tag`` is always kept.
        """
        if self.is_rank_0():
            self.checkpoint._prune_checkpoints(ckpt_path, keep_tag, max_num, max_mem)

    def load_ckpt(self, model: nn.Module, ckpt_path: str, optimizer=None, scheduler=None):
        return self.checkpoint.load_ckpt(model, ckpt_path, optimizer=optimizer, scheduler=scheduler)

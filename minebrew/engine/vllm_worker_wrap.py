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


def stateless_init_process_group(master_address, master_port, rank, world_size, device):
    """
    vLLM provides `StatelessProcessGroup` to create a process group
    without considering the global process group in torch.distributed.
    It is recommended to create `StatelessProcessGroup`, and then initialize
    the data-plane communication (NCCL) between external (train processes)
    and vLLM workers.
    """
    from vllm.distributed.device_communicators.pynccl import PyNcclCommunicator
    from vllm.distributed.utils import StatelessProcessGroup

    pg = StatelessProcessGroup.create(host=master_address, port=master_port, rank=rank, world_size=world_size)
    return PyNcclCommunicator(pg, device=device)


class WorkerWrap:
    def init_process_group(self, master_address, master_port, rank_offset, world_size):
        """Init torch process group for model weights update"""
        import torch

        assert torch.distributed.is_initialized(), "default torch process group must be initialized"

        # One rank per vLLM worker GPU. The mp executor places an engine's whole
        # TP*DP worker set in a single torch world (get_rank() is global across the
        # data-parallel replicas), so the plain offset already gives every worker a
        # unique weight-sync rank.
        rank = torch.distributed.get_rank() + rank_offset
        self._model_update_group = stateless_init_process_group(
            master_address,
            master_port,
            rank,
            world_size,
            self.device,
        )
        print(
            f"init_process_group: master_address={master_address}, master_port={master_port}, ",
            f"rank={rank}, world_size={world_size}",
        )

    def start_weight_sync(self):
        """Open a weight update.

        After loading, vLLM lays some weights out again for its kernels: on Blackwell the experts of a MoE model
        are reordered in place. ``load_weights`` writes the checkpoint's layout, so written bare over such a
        weight it leaves the kernel reading the wrong order, with no error. vLLM's reload views those weights
        back to the checkpoint's layout here and lays them out again in ``finish_weight_sync``.
        """
        from vllm.config import set_current_vllm_config
        from vllm.model_executor.model_loader.reload import start_reload
        from vllm.model_executor.model_loader.reload.direct import reloads_directly

        model = self.model_runner.model
        self._reloads = reloads_directly(model)
        if not self._reloads:
            print("[refit] this engine recorded no checkpoint layout: weights are written in place", flush=True)
            return
        with set_current_vllm_config(self.vllm_config):
            start_reload(model)

    def finish_weight_sync(self):
        """Close the weight update ``start_weight_sync`` opened."""
        from vllm.config import set_current_vllm_config
        from vllm.model_executor.model_loader.reload import finish_reload

        if not self._reloads:
            return
        model = self.model_runner.model
        if not hasattr(self, "_kept_weights"):
            # vLLM refuses an update that delivers fewer weights than the engine loaded at its start. The trainer
            # leaves its frozen weights out, and the engine keeps those from the checkpoint. What the first
            # update leaves out is declared as kept, so a later update that delivers less than the first stops.
            loaded, required = model.__dict__.get("_loaded_params"), model.__dict__.get("_required_params")
            params = dict(model.named_parameters(remove_duplicate=False))
            delivered = {params.get(name, name) for name in loaded or ()}  # a tied weight counts under either name
            kept = [name for name in required or () if params.get(name, name) not in delivered]
            self._kept_weights = sorted(kept) if loaded else []
            self.model_config.sleep_preserve_parameter_names = [
                *self.model_config.sleep_preserve_parameter_names,
                *self._kept_weights,
            ]
            print(
                f"[refit] {len(self._kept_weights)} of the engine's weights are not sent and keep their values"
                f"{': ' + ', '.join(self._kept_weights[:4]) + ', ...' if self._kept_weights else ''}",
                flush=True,
            )
        with set_current_vllm_config(self.vllm_config):
            finish_reload(model, self.model_config, self.device)
        self.model_runner.on_target_weights_replaced()

    def update_weights_packed(self, metas):
        """Receive ONE packed broadcast carrying many weights.

        ``metas`` is a list of ``(name, dtype, shape)``. Producer (rank 0 in
        the trainer) cats all tensors into a single uint8 buffer in the same
        order; here we split + reinterpret-cast back. Replaces thousands of
        per-tensor RPC+broadcast pairs with a handful of ~512 MiB ones.

        Dtype-faithful: each meta carries the sender's own per-param dtype, which
        may differ from ``model_config.dtype`` (e.g. an fp32-kept MoE router/gate).
        We reconstruct each tensor at its *sent* dtype
        (per-meta ``dtype.itemsize`` / ``view(dtype)``) and hand it to vLLM's
        ``load_weights``, which casts to that param's target dtype via
        ``param.data.copy_()``. We must therefore NOT assert a single uniform dtype
        here: the old assert forced every weight through bf16 and silently
        downcast fp32-kept params, corrupting routing.
        """
        import math

        import torch

        sizes = [math.prod(shape) * dtype.itemsize for _, dtype, shape in metas]

        buf = torch.empty(sum(sizes), dtype=torch.uint8, device="cuda")
        self._model_update_group.broadcast(buf, src=0, stream=torch.cuda.current_stream())

        weights = [
            (name, part.view(dtype).view(*shape)) for (name, dtype, shape), part in zip(metas, buf.split(sizes))
        ]
        from vllm.config import set_current_vllm_config

        with set_current_vllm_config(self.vllm_config):
            loaded = self.model_runner.model.load_weights(weights=weights)
        # Collect the names vLLM says it assigned, for the exact by-name coverage check
        # (debug.check_weight_update_equal). Only armed between reset/report calls.
        if getattr(self, "_weight_update_loaded", None) is not None and loaded:
            self._weight_update_loaded.update(loaded)
        # Warn on EVERY refit flush that vLLM ignored entirely (loaded nothing): a real
        # name-format break silently drops those updates -> stale rollout weights.
        # `load_weights` returns the set of *vLLM-internal* param names it assigned, which
        # differ from the HF names we send (vLLM's WeightsMapper strips the outer `model.`
        # prefix and fuses qkv/gate_up), so a per-name diff against our sent names would
        # false-positive on every remapped/fused weight. Keying off "loaded 0 of N" avoids
        # that: a healthy flush maps to >0 params; only a genuine mismatch maps to none.
        # No other refit logging.
        if loaded is not None and len(loaded) == 0 and weights:
            print(
                f"[refit] WARNING: vLLM loaded 0 of {len(weights)} refit weights in a flush "
                f"(names unrecognized -> dropped, rollout stays stale); sample sent: "
                f"{[name for name, _ in weights][:10]}",
                flush=True,
            )
        del buf

    def gpu_uuid(self):
        import torch

        return str(torch.cuda.get_device_properties(self.device).uuid)

    def reset_weight_update_check(self):
        """Start collecting the param names ``load_weights`` assigns in the coming broadcast."""
        self._weight_update_loaded = set()

    def weight_update_missing(self):
        """This worker's float params that the broadcast never assigned, by exact name.

        ``None`` when the names are not comparable: either the model reports nothing, or it
        reports names from a different namespace than ``named_parameters()`` (vLLM models are
        free to return the pre-mapping or the fused name). The subset test is what makes this
        safe: without it, a namespace mismatch reads as "the whole model is stale", which is
        how a by-name check false-alarms.

        A weight the refit skips on purpose is listed too (a tied ``lm_head`` is never sent
        because it reaches vLLM through ``embed_tokens``), so read the names, not the count.
        """
        loaded, self._weight_update_loaded = getattr(self, "_weight_update_loaded", None), None
        if not loaded:
            return None
        held = {name for name, param in self.model_runner.model.named_parameters() if param.is_floating_point()}
        return sorted(held - loaded) if loaded <= held else None

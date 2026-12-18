# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

"""GPU polls for the board: every GPU of the cluster, labelled with the role this run gave it."""

import threading
import time

import ray
from ray.util.scheduling_strategies import NodeAffinitySchedulingStrategy

from minebrew import board
from minebrew.trainer.utils.logging_utils import init_logger

logger = init_logger(__name__)


@ray.remote(num_cpus=0)
class NodeGpus:
    """Read every GPU of one node through NVML, independent of which process holds it."""

    def __init__(self):
        import pynvml

        pynvml.nvmlInit()
        self._nvml = pynvml
        self._node = ray.util.get_node_ip_address()
        self._handles = [pynvml.nvmlDeviceGetHandleByIndex(i) for i in range(pynvml.nvmlDeviceGetCount())]

    def sample(self) -> list[dict]:
        gpus = []
        for index, handle in enumerate(self._handles):
            memory = self._nvml.nvmlDeviceGetMemoryInfo(handle)
            gpus.append(
                {
                    "uuid": self._nvml.nvmlDeviceGetUUID(handle).removeprefix("GPU-"),
                    "node": self._node,
                    "index": index,
                    "util": self._nvml.nvmlDeviceGetUtilizationRates(handle).gpu,
                    "mem": memory.used / 2**30,
                    "total": memory.total / 2**30,
                }
            )
        return gpus


def monitor_gpus(run_dir, train_groups, vllm_engines, interval: float = 30.0) -> None:
    """Append a poll of every GPU node to the board from a daemon thread.

    Roles come from the device UUIDs the FSDP workers and vLLM workers report, so they hold for
    any placement; GPUs this run does not own are "other".
    """
    roles = {}
    for group in filter(None, train_groups):
        roles.update(dict.fromkeys(ray.get(group.async_run_method(method_name="gpu_uuid")), "train"))
    for uuids in ray.get([engine.gpu_uuids.remote() for engine in vllm_engines]):
        roles.update(dict.fromkeys(uuids, "rollout"))
    monitors = [
        NodeGpus.options(scheduling_strategy=NodeAffinitySchedulingStrategy(node["NodeID"], soft=False)).remote()
        for node in ray.nodes()
        if node["Alive"] and node["Resources"].get("GPU")
    ]

    def poll():
        while True:
            try:
                gpus = [gpu for node in ray.get([m.sample.remote() for m in monitors]) for gpu in node]
                for gpu in gpus:
                    gpu["role"] = roles.get(gpu.pop("uuid"), "other")
                board.log_hardware(run_dir, gpus)
            except (ray.exceptions.RayError, OSError) as error:  # a failed poll skips one point, the next retries
                logger.warning(f"GPU poll failed: {error!r}")
            time.sleep(interval)

    threading.Thread(target=poll, name="gpu-monitor", daemon=True).start()

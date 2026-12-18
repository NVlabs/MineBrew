# Third-Party Notices

This document lists the third-party open-source software contained in or used
by this repository, together with the applicable licenses.

## 1. Third-party code contained in this repository

### Molt and Polar — Apache License 2.0

MineBrew grew out of two NVIDIA projects:
[Molt](https://github.com/NVIDIA-NeMo/labs-molt) (the trainer) and
[Polar](https://github.com/NVIDIA-NeMo/ProRL-Agent-Server) (agent rollouts),
both Copyright (c) NVIDIA CORPORATION & AFFILIATES and licensed under the
Apache License, Version 2.0 (see [LICENSE](LICENSE) for the full text).

### OpenRLHF — Apache License 2.0

Molt is a derivative work of [OpenRLHF](https://github.com/OpenRLHF/OpenRLHF),
Copyright (c) OpenRLHF contributors, licensed under the Apache License,
Version 2.0 (see [LICENSE](LICENSE) for the full text). The files MineBrew
keeps from it, under `minebrew/trainer/`, `minebrew/engine/` and
`minebrew/run.py`, carry an attribution notice in their header.

### verl — Apache License 2.0

`minebrew/trainer/utils/seqlen_balancing.py` is copied from
[verl](https://github.com/volcengine/verl),
Copyright 2024 Bytedance Ltd. and/or its affiliates, licensed under the
Apache License, Version 2.0 (see [LICENSE](LICENSE) for the full text).

### SkyPilot — Apache License 2.0

`minebrew/trainer/utils/logging_utils.py` is adapted from
[SkyPilot](https://github.com/skypilot-org/skypilot) (`sky/sky_logging.py`),
Copyright (c) SkyPilot authors, licensed under the Apache License,
Version 2.0 (see [LICENSE](LICENSE) for the full text).

### Harbor — Apache License 2.0

The agent presets in `minebrew/harness/presets/` follow the way
[Harbor](https://github.com/harbor-framework/harbor) installs and starts the
same agents (commands, flags and environment), so that an agent behaves in
training as it does in a Harbor evaluation. Harbor is Copyright (c) the Harbor
authors and licensed under the Apache License, Version 2.0 (see
[LICENSE](LICENSE) for the full text).

### DeepEP — MIT License

`dockerfile/deepep.patch` is a build patch against
[DeepEP](https://github.com/deepseek-ai/DeepEP), Copyright (c) 2025 DeepSeek.
The patch comes from [NeMo AutoModel](https://github.com/NVIDIA-NeMo/Automodel)
(`docker/common/deepep.patch`, Apache License 2.0). DeepEP is licensed under
the MIT License:

```
MIT License

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 2. Third-party dependencies (not distributed in this repository)

The following packages are declared in `requirements.txt` / `pyproject.toml`.
Their source code is not contained in this repository.

| Package | License | Source |
|---|---|---|
| accelerate | Apache-2.0 | https://github.com/huggingface/accelerate |
| coverage (test) | Apache-2.0 | https://github.com/coveragepy/coveragepy |
| datasets | Apache-2.0 | https://github.com/huggingface/datasets |
| dion | MIT | https://github.com/microsoft/dion |
| e2b | MIT | https://github.com/e2b-dev/E2B |
| einops | MIT | https://github.com/arogozhnikov/einops |
| fastapi | MIT | https://github.com/fastapi/fastapi |
| grpcio | Apache-2.0 | https://github.com/grpc/grpc |
| httpx | BSD-3-Clause | https://github.com/encode/httpx |
| huggingface_hub | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| nemo-automodel | Apache-2.0 | https://github.com/NVIDIA-NeMo/Automodel |
| optree | Apache-2.0 | https://github.com/metaopt/optree |
| packaging | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| peft | Apache-2.0 | https://github.com/huggingface/peft |
| pydantic | MIT | https://github.com/pydantic/pydantic |
| pynvml | BSD-3-Clause | https://github.com/gpuopenanalytics/pynvml |
| pytest (test) | MIT | https://github.com/pytest-dev/pytest |
| pytest-asyncio (test) | Apache-2.0 | https://github.com/pytest-dev/pytest-asyncio |
| pyyaml | MIT | https://github.com/yaml/pyyaml |
| ray | Apache-2.0 | https://github.com/ray-project/ray |
| torch | BSD-3-Clause | https://github.com/pytorch/pytorch |
| torchdata | BSD-3-Clause | https://github.com/pytorch/data |
| torchmetrics | Apache-2.0 | https://github.com/Lightning-AI/torchmetrics |
| tqdm | MPL-2.0 AND MIT | https://github.com/tqdm/tqdm |
| transformers | Apache-2.0 | https://github.com/huggingface/transformers |
| uvicorn | BSD-3-Clause | https://github.com/Kludex/uvicorn |
| vllm | Apache-2.0 | https://github.com/vllm-project/vllm |
| wheel | MIT | https://github.com/pypa/wheel |

## 3. Software in the Docker image

The MineBrew image (`dockerfile/Dockerfile`) starts from
`pytorch/pytorch:2.14.0-cuda13.0-cudnn9-devel` and holds the packages of
section 2 together with the software below. The base image, with PyTorch,
CUDA, cuDNN and its Ubuntu packages, comes under its own licenses. Each Python
package in the image keeps its license text in its `dist-info` folder, and
each Ubuntu package in `/usr/share/doc/<package>/copyright`.

| Software | License | Source |
|---|---|---|
| Apptainer | BSD-3-Clause | https://github.com/apptainer/apptainer |
| Buildah | Apache-2.0 | https://github.com/containers/buildah |
| causal-conv1d | BSD-3-Clause | https://github.com/Dao-AILab/causal-conv1d |
| DeepEP | MIT | https://github.com/deepseek-ai/DeepEP |
| fla-core, flash-linear-attention | MIT | https://github.com/fla-org/flash-linear-attention |
| flash-attention | BSD-3-Clause | https://github.com/Dao-AILab/flash-attention |
| ftfy | Apache-2.0 | https://github.com/rspeer/python-ftfy |
| mamba | Apache-2.0 | https://github.com/state-spaces/mamba |
| nvidia-cudnn-frontend | Apache-2.0 AND MIT | https://github.com/NVIDIA/cudnn-frontend |
| nvidia-cutlass-dsl | NVIDIA Software License Agreement | https://github.com/NVIDIA/cutlass |
| nvidia-mathdx | License Agreement for NVIDIA Math Libraries | https://developer.nvidia.com/cufftdx-downloads |
| NVSHMEM (nvidia-nvshmem-cu13) | NVIDIA proprietary | https://developer.nvidia.com/nvshmem |
| open_clip_torch | MIT | https://github.com/mlfoundations/open_clip |
| quack-kernels | Apache-2.0 | https://pypi.org/project/quack-kernels/ |
| tile-kernels | MIT | https://github.com/deepseek-ai/TileKernels |
| timm | Apache-2.0 | https://github.com/huggingface/pytorch-image-models |
| tini | MIT | https://github.com/krallin/tini |
| TransformerEngine | Apache-2.0 | https://github.com/NVIDIA/TransformerEngine |
| wcwidth | MIT | https://github.com/jquast/wcwidth |

The image also installs Ubuntu packages with `apt-get` (among them `fuse3`,
`iptables`, `nftables` and `rdma-core`), some of them under the GNU GPL or
LGPL.

## 4. Software MineBrew downloads at run time

A run downloads what its config names, and none of it is part of this
repository or of the image: the agent a harness file selects (for example pi,
Codex, Claude Code, OpenCode or Hermes), the model weights, and the task
images of a dataset. Each comes under its own license or terms of use, which
are yours to check.

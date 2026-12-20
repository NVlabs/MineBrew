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
# MineBrew bundles training, vLLM and rollout gateways on CUDA 13.
# Match the base PyTorch to the vLLM pin before building any native extensions.
# Docker sandboxes use the host daemon. Apptainer runs inside this image.
#
# Build:  docker build -f dockerfile/Dockerfile -t minebrew:cu13 .
# Run:    see README.md
ARG BASE_IMAGE=pytorch/pytorch:2.14.0-cuda13.0-cudnn9-devel
FROM ${BASE_IMAGE}

# Ubuntu 24.04 system python is PEP-668 "externally-managed" -> allow pip into it.
ENV PIP_BREAK_SYSTEM_PACKAGES=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive \
    RDMA_CORE_HOME=/opt/rdma-core/build

# Build for Ampere, Hopper and Blackwell. DeepEP requires Hopper or newer.
ARG SITE=/usr/local/lib/python3.12/dist-packages
ARG ARCH_LIST="8.0 9.0 10.0"
ARG NVTE_CUDA_ARCHS="80;90;100"
ARG DEEPEP_ARCH_LIST="9.0 10.0"

# Use PyTorch's own NCCL and cuDNN headers to match the libraries loaded at runtime.
ENV NCCL_HOME=${SITE}/nvidia/nccl \
    NVTE_NCCL_HOME=${SITE}/nvidia/nccl \
    CUDNN_HOME=${SITE}/nvidia/cudnn \
    CUDNN_PATH=${SITE}/nvidia/cudnn

# Preseed tzdata so upgrades run without a prompt.
RUN ln -snf /usr/share/zoneinfo/Etc/UTC /etc/localtime && echo Etc/UTC > /etc/timezone && \
    echo 'tzdata tzdata/Areas select Etc' | debconf-set-selections && \
    echo 'tzdata tzdata/Zones/Etc select UTC' | debconf-set-selections && \
    apt-get update && apt-get install -y --no-install-recommends \
        build-essential gdb git libomp-dev python3-dev \
        libopenmpi-dev libnvidia-ml-dev ca-certificates \
        pkg-config cython3 cmake ninja-build && \
    rm -rf /var/lib/apt/lists/*

# Install build dependencies before --no-build-isolation. Pin the base torch packages
# so transitive dependencies (including dion's) cannot replace them.
RUN T=$(python -c "import torch; print(torch.__version__)") && \
    TV=$(python -c "import torchvision; print(torchvision.__version__)") && \
    TA=$(python -c "import torchaudio; print(torchaudio.__version__)") && \
    printf 'torch==%s\ntorchvision==%s\ntorchaudio==%s\n' "$T" "$TV" "$TA" > /opt/torch-pin.txt && \
    python -m pip install --upgrade pip setuptools && \
    python -m pip install --ignore-installed --no-deps wheel && \
    python -m pip install -c /opt/torch-pin.txt pybind11 setuptools_scm ninja cmake pydantic onnxscript onnx importlib_metadata && \
    (python -m pip uninstall -y xgboost pynvml opencv-python-headless || true) && \
    python -m pip install -c /opt/torch-pin.txt "dion @ git+https://github.com/microsoft/dion.git"

# Transformer Engine uses PyTorch's headers and vLLM's cuDNN frontend range.
# Resolve its other dependencies separately to preserve the torch pin.
RUN python -m pip install nvidia-mathdx==25.1.1 "nvidia-cudnn-frontend>=1.31.0,<1.33" && \
    git clone https://github.com/NVIDIA/TransformerEngine.git /opt/TransformerEngine && \
    cd /opt/TransformerEngine && git fetch origin v2.21.0 && git checkout FETCH_HEAD && \
    git submodule update --init --recursive && \
    CPATH="$(for d in ${SITE}/nvidia/*/include; do printf '%s:' "$d"; done)${CPATH:-}" \
    NVTE_FRAMEWORK=pytorch NVTE_RELEASE_BUILD=0 NVTE_BUILD_METAPACKAGE=0 NVTE_NO_LOCAL_VERSION=1 NVTE_WITH_NCCL_EP=0 \
    NVTE_CUDA_ARCHS="${NVTE_CUDA_ARCHS}" NVTE_BUILD_MAX_JOBS=8 NVTE_BUILD_THREADS_PER_JOB=8 \
        python -m pip install --no-cache-dir --no-build-isolation --no-deps -v . && \
    cd / && rm -rf /opt/TransformerEngine

# torch 2.14's headers need C++20; flash-attn, causal_conv1d and mamba still ask for C++17.
RUN git clone https://github.com/Dao-AILab/flash-attention.git /opt/flash-attention && \
    cd /opt/flash-attention && git checkout v2.8.3 && \
    sed -i 's/-std=c++17/-std=c++20/g' setup.py && \
    CPATH="$(for d in ${SITE}/nvidia/*/include; do printf '%s:' "$d"; done)${CPATH:-}" \
    FLASH_ATTENTION_FORCE_BUILD=TRUE MAX_JOBS=8 TORCH_CUDA_ARCH_LIST="${ARCH_LIST}" \
        python -m pip install --no-build-isolation --no-deps . && \
    cd / && rm -rf /opt/flash-attention

# causal-conv1d and mamba need C++20 and replacements for the CUB helpers removed in CUDA 13.
RUN for repo in "https://github.com/Dao-AILab/causal-conv1d.git@v1.6.2@/opt/causal-conv1d@CAUSAL_CONV1D_FORCE_BUILD" \
                "https://github.com/state-spaces/mamba.git@v2.3.2.post1@/opt/mamba@MAMBA_FORCE_BUILD"; do \
        url="${repo%%@*}"; rest="${repo#*@}"; tag="${rest%%@*}"; rest="${rest#*@}"; dir="${rest%%@*}"; flag="${rest#*@}"; \
        git clone "$url" "$dir" && cd "$dir" && git checkout "$tag" && \
        sed -i 's/-std=c++17/-std=c++20/g' setup.py && \
        find csrc -type f \( -name '*.cu' -o -name '*.cuh' -o -name '*.h' -o -name '*.cpp' \) \
            -exec sed -i -e 's/cub::LaneId()/(threadIdx.x \& 31u)/g' -e 's/cub::CTA_SYNC()/__syncthreads()/g' {} + && \
        CPATH="$(for d in ${SITE}/nvidia/*/include; do printf '%s:' "$d"; done)${CPATH:-}" \
        env "${flag}=TRUE" MAX_JOBS=8 TORCH_CUDA_ARCH_LIST="${ARCH_LIST}" \
            python -m pip install --no-build-isolation --no-deps . && cd /; \
    done && rm -rf /opt/causal-conv1d /opt/mamba

# Use AutoModel's DeepEP commit and patch (docker/common/deepep.patch) for NVSHMEM 3.6.5.
# Link against the same RDMA libraries at build time and runtime.
COPY dockerfile/deepep.patch /opt/deepep.patch
RUN apt-get update && apt-get install -y --allow-change-held-packages rdma-core libibverbs-dev && \
    apt-get clean && \
    ARCH_LIB=$(dpkg-architecture -qDEB_HOST_MULTIARCH 2>/dev/null || echo x86_64-linux-gnu) && \
    { test -f /usr/lib/${ARCH_LIB}/libmlx5.so || ln -sf /usr/lib/${ARCH_LIB}/libmlx5.so.1 /usr/lib/${ARCH_LIB}/libmlx5.so; } && \
    mkdir -p ${RDMA_CORE_HOME} && \
    ln -sfn /usr/include ${RDMA_CORE_HOME}/include && \
    ln -sfn /usr/lib/${ARCH_LIB} ${RDMA_CORE_HOME}/lib && \
    git clone https://github.com/deepseek-ai/DeepEP.git /opt/DeepEP && \
    cd /opt/DeepEP && \
    git fetch origin 96e3d1fc77be942438673e88b07be21d454af8a9 && git checkout FETCH_HEAD && \
    patch -p1 < /opt/deepep.patch && \
    python -m pip install --no-cache-dir nvidia-nvshmem-cu13==3.6.5 && \
    NVSHMEM_LIB_PATH=$(pip show nvidia-nvshmem-cu13 | grep "Location:" | cut -d' ' -f2)/nvidia/nvshmem/lib && \
    ln -sf ${NVSHMEM_LIB_PATH}/libnvshmem_host.so.3 ${NVSHMEM_LIB_PATH}/libnvshmem_host.so && \
    env RDMA_CORE_HOME=${RDMA_CORE_HOME} HYBRID_EP_MULTINODE=1 \
        LD_LIBRARY_PATH=/usr/local/cuda/lib64/:${LD_LIBRARY_PATH:-} \
        TORCH_CUDA_ARCH_LIST="${DEEPEP_ARCH_LIST}" MAX_JOBS=8 \
        python -m pip install --no-cache-dir --no-build-isolation -v . && \
    apt-get purge -y libnvidia-ml-dev && apt-get autoremove -y && \
    rm -rf /var/lib/apt/lists/* /opt/deepep.patch && cd / && rm -rf /opt/DeepEP

# The per-commit vLLM wheel supports Qwen4, Muse Glimmer and direct weight reload. Let it choose
# torchvision and torchaudio, then refresh their pins. The audio extra lets vLLM
# load Nemotron-Omni's sound encoder even for vision-only runs.
ARG VLLM_COMMIT=6ca1689775ec27c2bbc0341aabc3e939feb2e56c
ARG VLLM_VERSION=0.36.0rc1.dev433+g6ca168977
RUN { grep '^torch==' /opt/torch-pin.txt; echo 'transformers==5.22.2'; } > /tmp/vllm-pin.txt && \
    python -m pip install -c /tmp/vllm-pin.txt --extra-index-url https://wheels.vllm.ai/${VLLM_COMMIT} \
        "vllm[audio]==${VLLM_VERSION}" && \
    python -c "import torch, torchvision, torchaudio; print(*(f'{m.__name__}=={m.__version__}' for m in (torch, torchvision, torchaudio)), sep='\n')" \
        > /opt/torch-pin.txt && cat /opt/torch-pin.txt && rm /tmp/vllm-pin.txt

# Install the remaining dependencies, including the pinned AutoModel checkout.
# Resolve Ray and flash-linear-attention separately from the native stack.
ARG INSTALL_TEST_DEPS=0
COPY requirements.txt /tmp/requirements.txt
RUN if [ "$INSTALL_TEST_DEPS" = "1" ]; then python -m pip install coverage pytest pytest-asyncio; fi && \
    python -m pip install ftfy open_clip_torch timm wcwidth && \
    grep -ivE '^[[:space:]]*(dion|vllm|torch|torchvision|torchaudio|transformer[-_]engine|flash[-_]attn|flash[-_]linear[-_]attention|fla([-_]core)?|mamba[-_]ssm|causal[-_]conv1d|deep[-_]ep|ray)([=<>!~ ]|$)' \
        /tmp/requirements.txt > /tmp/req.filtered.txt && \
    python -m pip install -c /opt/torch-pin.txt -r /tmp/req.filtered.txt && \
    python -m pip install "ray[default]==2.55.0" && \
    python -m pip install --no-cache-dir --no-deps "flash-linear-attention==0.5.2" "fla-core==0.5.2" && \
    python -c "import importlib.util as u; assert u.find_spec('fla.ops.cp') and u.find_spec('fla.modules.convolution') and u.find_spec('fla.ops.gated_delta_rule'), 'fla CP ops missing'" && \
    rm -f /tmp/requirements.txt /tmp/req.filtered.txt

# The pinned transformers fails to import alongside kernels.
RUN python -m pip uninstall -y kernels

# DSA sparse attention uses vLLM's tilelang and TVM FFI.
RUN python -m pip install --no-cache-dir -c /opt/torch-pin.txt "tile-kernels==1.0.0"
# Mount this cache to reuse compiled DSA kernels across containers.
ENV TILELANG_CACHE_DIR=/root/.cache/tilelang

# Keep quack and CUTLASS DSL compatible with mamba_ssm.
RUN python -m pip install -c /opt/torch-pin.txt "quack-kernels==0.6.5" "nvidia-cutlass-dsl[cu13]==4.8.0"

# Overlay AutoModel's pinned CuTe DSL package on FlashAttention 2 for Qwen4 sparse attention.
ARG FLASH_ATTN_CUTE_REF=b038b4974f26ba3bc8ab3c8b840c60b0432ce39b
RUN git clone --filter=blob:none https://github.com/Dao-AILab/flash-attention.git /opt/fa4 && \
    cd /opt/fa4 && git checkout ${FLASH_ATTN_CUTE_REF} && \
    python -m pip wheel --no-cache-dir --no-deps -w /tmp/fa4 /opt/fa4/flash_attn/cute && \
    python -m pip install --no-cache-dir --no-deps /tmp/fa4/*.whl && \
    test -f "$(python -c 'import flash_attn, os; print(os.path.dirname(flash_attn.__file__))')/cute/block_sparsity.py" && \
    cd / && rm -rf /opt/fa4 /tmp/fa4
ENV FLASH_ATTENTION_CUTE_DSL_CACHE_ENABLED=1

# Install NVSHMEM last. PyTorch may have restored 3.4.5, which lacks the
# nvshmem_selected_device_transport symbol required by DeepEP.
RUN python -m pip install --no-deps --force-reinstall nvidia-nvshmem-cu13==3.6.5 && \
    NVSHMEM_LIB_PATH=$(pip show nvidia-nvshmem-cu13 | awk '/^Location:/{print $2}')/nvidia/nvshmem/lib && \
    ln -sf ${NVSHMEM_LIB_PATH}/libnvshmem_host.so.3 ${NVSHMEM_LIB_PATH}/libnvshmem_host.so

# Register torch's bundled nvidia libs on the loader path (vLLM pulls nvidia-* wheels),
# plus z3's, which ships libz3 that tvm-ffi (tilelang) loads at import.
RUN { find ${SITE}/nvidia -mindepth 2 -maxdepth 2 -type d -name lib | sort; echo ${SITE}/z3/lib; } \
        > /etc/ld.so.conf.d/python-nvidia-libs.conf && ldconfig

# The entrypoint enables the compatibility driver on older hosts only.
# Adding it to ldconfig at build time would override native drivers too.
RUN apt-get update && apt-get install -y --no-install-recommends cuda-compat-13-0 && \
    rm -rf /var/lib/apt/lists/*

# Docker tasks: the CLI and buildx only; the daemon is the host's.
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker:29-cli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/local/libexec/docker/cli-plugins/docker-buildx
# Apptainer manages cgroups without systemd, shares loop devices for identical
# task images and isolates each sandbox's /dev. Buildah works without a Docker daemon.
ARG APPTAINER_VERSION=1.5.3
RUN apt-get update && apt-get install -y --no-install-recommends buildah curl fuse3 iptables nftables tini && \
    curl -fsSL -o /tmp/apptainer.deb \
        https://github.com/apptainer/apptainer/releases/download/v${APPTAINER_VERSION}/apptainer_${APPTAINER_VERSION}_amd64.deb && \
    apt-get install -y --no-install-recommends /tmp/apptainer.deb && \
    rm -rf /tmp/apptainer.deb /var/lib/apt/lists/* && \
    sed -i -e 's/^systemd cgroups = yes/systemd cgroups = no/' \
           -e 's/^shared loop devices = no/shared loop devices = yes/' \
           -e 's/^max loop devices = .*/max loop devices = 2048/' \
           -e 's/^mount dev = yes/mount dev = minimal/' /etc/apptainer/apptainer.conf && \
    grep -qx 'systemd cgroups = no' /etc/apptainer/apptainer.conf && \
    grep -qx 'shared loop devices = yes' /etc/apptainer/apptainer.conf && \
    grep -qx 'mount dev = minimal' /etc/apptainer/apptainer.conf && \
    mkdir -p /var/lib/apptainer/mnt/session /var/lib/apptainer/empty

# The project skills refer to the bundled docs and examples.
COPY minebrew /opt/minebrew/minebrew
COPY docs /opt/minebrew/docs
COPY examples /opt/minebrew/examples
COPY pyproject.toml README.md requirements.txt /opt/minebrew/
RUN python -m pip install --no-deps /opt/minebrew && mbrew --help > /dev/null

# Check lazy imports in the CPU-only builder. DeepEP needs libcuda at import.
RUN python -c "import importlib; \
[importlib.import_module(m) for m in ('minebrew.run','minebrew.trainer.rl_trainer','minebrew.trainer.workers.policy_actor','minebrew.gateway.actor','minebrew.board','e2b','torch','transformers','ray','nemo_automodel','quack','quack.layout_utils','fla','tilelang','tvm_ffi','transformer_engine.pytorch','flash_attn','causal_conv1d','mamba_ssm','flashinfer','vllm')]; \
print('BUILD IMPORT CHECK OK')"

COPY dockerfile/docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod a+x /app/docker-entrypoint.sh
ENTRYPOINT ["tini", "-g", "--", "/app/docker-entrypoint.sh"]
CMD ["sleep", "infinity"]

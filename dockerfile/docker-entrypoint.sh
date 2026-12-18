#!/bin/bash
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

export PATH=/root/.local/bin:$PATH

# Use the CUDA 13 compatibility driver on pre-580 hosts. Override with MINEBREW_CUDA_COMPAT=1 or 0.
COMPAT_DIR=/usr/local/cuda/compat
# Read by ldconfig before the folder that holds the host driver's libcuda.
COMPAT_CONF=/etc/ld.so.conf.d/00-cuda-compat.conf
if [[ -d "${COMPAT_DIR}" ]]; then
    # Fall back to /proc when nvidia-smi is unavailable.
    DRV=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1 | cut -d. -f1)
    [[ -z "${DRV}" ]] && DRV=$(grep -oE 'Kernel Module +[0-9]+' /proc/driver/nvidia/version 2>/dev/null | grep -oE '[0-9]+$')
    case "${MINEBREW_CUDA_COMPAT:-auto}" in
        1|on|force) USE_COMPAT=1 ;;
        0|off)      USE_COMPAT= ;;
        *)          if [[ -n "${DRV}" && "${DRV}" -lt 580 ]]; then USE_COMPAT=1; else USE_COMPAT=; fi ;;
    esac
    if [[ -n "${USE_COMPAT}" ]]; then
        # docker exec skips this shell, so update the container's loader cache where writable.
        export LD_LIBRARY_PATH="${COMPAT_DIR}:${LD_LIBRARY_PATH}"
        { echo "${COMPAT_DIR}" > "${COMPAT_CONF}" && ldconfig; } 2>/dev/null ||
            echo "[minebrew] cannot write ${COMPAT_CONF}: pass -e LD_LIBRARY_PATH=${LD_LIBRARY_PATH} to docker exec"
        echo "[minebrew] CUDA forward-compat ON (host driver=${DRV:-unknown} < 580) -> ${COMPAT_DIR}"
    elif [[ -e "${COMPAT_CONF}" ]]; then  # switched on by an earlier start of this container
        rm -f "${COMPAT_CONF}" && ldconfig
    fi
fi

# cgroup v2 can delegate Apptainer resource limits only from an empty parent.
if [[ -w /sys/fs/cgroup/cgroup.subtree_control ]]; then
    mkdir -p /sys/fs/cgroup/init
    for pid in $(cat /sys/fs/cgroup/cgroup.procs); do echo "$pid" > /sys/fs/cgroup/init/cgroup.procs 2>/dev/null || true; done
    echo "+cpuset +cpu +io +memory +pids" > /sys/fs/cgroup/cgroup.subtree_control 2>/dev/null || true
fi

exec "$@"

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

"""``_prune_checkpoints`` disk-budget observability.

``overflow_mem`` sums every subdir (incl. ``current_tag``), but ``current_tag`` is
never an eviction candidate. If it alone exceeds ``--ckpt.max_mem``, the loop runs
out of candidates; it must warn instead of leaving the dir over budget silently.
"""

import os
import time

from minebrew.trainer.fsdp.checkpoint import CheckpointManager


class _FakeStrategy:
    def __init__(self):
        self.messages = []

    def print(self, *msg):
        self.messages.append(" ".join(str(m) for m in msg))


def _cm(strategy=None) -> CheckpointManager:
    return CheckpointManager(strategy or _FakeStrategy())


def _make_ckpt_dir(root: str, name: str, size_bytes: int, age_s: float = 0.0) -> str:
    path = os.path.join(root, name)
    os.makedirs(path, exist_ok=True)
    # Sparse file: _dir_size uses os.path.getsize, which honors the logical size
    # `truncate` sets without actually writing/allocating size_bytes of data.
    with open(os.path.join(path, "weights.bin"), "wb") as f:
        f.truncate(size_bytes)
    if age_s:
        stamp = time.time() - age_s
        os.utime(path, (stamp, stamp))
    return path


def test_regular_checkpoints_evicted_under_max_mem(tmp_path):
    """Baseline: max_mem eviction removes the oldest non-current checkpoints."""
    root = str(tmp_path)
    _make_ckpt_dir(root, "step-1", 10 * 1024**2, age_s=20)
    _make_ckpt_dir(root, "step-2", 10 * 1024**2, age_s=10)
    _make_ckpt_dir(root, "step-3", 10 * 1024**2, age_s=0)

    cm = _cm()
    # ~25MB budget: one regular checkpoint (oldest first) must go.
    cm._prune_checkpoints(root, current_tag="step-3", max_num=0, max_mem=25 / 1024)

    remaining = set(os.listdir(root))
    assert "step-1" not in remaining  # oldest evicted first
    assert "step-3" in remaining  # current_tag always survives


def test_warns_after_regular_candidates_are_exhausted(tmp_path):
    """Older checkpoints are evicted first (the loop re-evaluates usage after each
    deletion), but the current one alone still exceeds the budget: warn, keep it.
    """
    root = str(tmp_path)
    _make_ckpt_dir(root, "step-1", 5 * 1024**2, age_s=20)
    _make_ckpt_dir(root, "step-2", 5 * 1024**2, age_s=10)
    _make_ckpt_dir(root, "step-5", 20 * 1024**2, age_s=0)

    strategy = _FakeStrategy()
    cm = _cm(strategy)
    cm._prune_checkpoints(root, current_tag="step-5", max_num=0, max_mem=15 / 1024)

    assert set(os.listdir(root)) == {"step-5"}
    assert any("only the current checkpoint remains" in m for m in strategy.messages)


def test_no_warning_when_regular_eviction_satisfies_budget(tmp_path):
    """Sanity check: the warning is specific to the "nothing left to evict" case, not
    fired whenever max_mem is set.
    """
    root = str(tmp_path)
    _make_ckpt_dir(root, "step-1", 10 * 1024**2, age_s=10)
    _make_ckpt_dir(root, "step-2", 10 * 1024**2, age_s=0)

    strategy = _FakeStrategy()
    cm = _cm(strategy)
    # ~15MB budget: evicting step-1 (the regular candidate) satisfies it.
    cm._prune_checkpoints(root, current_tag="step-2", max_num=0, max_mem=15 / 1024)

    assert set(os.listdir(root)) == {"step-2"}
    assert not strategy.messages

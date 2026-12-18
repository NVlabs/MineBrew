# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Base interface for trajectory builders."""

from __future__ import annotations

from abc import ABC, abstractmethod

from minebrew.trajectory.models import CompletionSession, Trajectory


class BaseTrajectoryBuilder(ABC):
    """Strategy plugin that converts a completion session into a trajectory.

    A new builder is made for each session, and ``builder.config`` arrives as the keyword arguments of
    ``__init__``. A builder without an ``__init__`` takes no options, so a key in its config stops the launch.
    """

    @abstractmethod
    async def build(self, session: CompletionSession) -> Trajectory:
        """Build a trajectory from a session with ordered completions."""

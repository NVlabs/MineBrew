# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Ready-made harnesses for popular agents, one file each.

A preset installs its pinned agent under ``/opt/minebrew`` (``install_command``), writes the agent's config into
the session and returns its run command. ``minebrew.harness.HARNESSES`` lists them by name. An agent that is not
here needs no change to MineBrew: wrap its command with the ``shell`` preset, or point ``[agent] harness`` at your
own ``BaseHarness``.
"""

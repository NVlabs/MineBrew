# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The gateway: runs the sessions, passes the agents' model calls to the engines and records them."""


def session_label(session_id: str) -> str:
    """Show a searchable suffix in logs. The full ID authenticates live requests."""
    return f"...{session_id[-8:]}" if len(session_id) > 8 else "***"

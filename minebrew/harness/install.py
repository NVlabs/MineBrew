# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Pieces of the one POSIX-sh snippet a preset returns from ``install_command()``.

The snippet installs a pinned agent, with its own Node or Python, into ``/opt/minebrew/<harness>-<version>`` and
writes a marker holding its own hash last. A run that finds the marker is a no-op, so the same snippet bakes the
agent into a task image and still guards the INIT step of every session. A failed install leaves no marker, and
the next run starts clean.

Each helper returns shell commands that work on ``$P`` (the prefix) and ``$libc`` (``gnu`` or ``musl``), which
``ensure`` sets. They need root, curl and tar.
"""

from __future__ import annotations

import hashlib
import shlex
from collections.abc import Mapping, Sequence
from typing import TypeVar

INSTALL_ROOT = "/opt/minebrew"
MARKER = ".minebrew-install"
NODE_VERSION = "24.22.2"
UV_VERSION = "0.13.6"
PYTHON_VERSION = "3.12.16"

Artifact = tuple[str, str]  # (url, sha256)
T = TypeVar("T")

_NODE: dict[str, Artifact] = {
    "gnu": (
        f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz",
        "361718c444e49af2ca5a110c83ba6a8901143f23ab285ebbef0341f391f482a9",
    ),
    "musl": (
        f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64-musl.tar.gz",
        "11ebd16c8d7819c0675211225505273d7aea305a8dd85a9c0aeb1fbec2343320",
    ),
}
_UV: Artifact = (
    f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-x86_64-unknown-linux-musl.tar.gz",
    "5d61f26b6c7213779eda90edc6971ea6b0b796bfb8d49a574c8ad69b59838548",
)

_LIBC = (
    "if [ -e /lib/ld-musl-x86_64.so.1 ]; then libc=musl; else\n"
    "    libc=gnu; v=$(getconf GNU_LIBC_VERSION 2>/dev/null | cut -d' ' -f2); m=${v#*.}\n"
    '    [ "${v%%.*}" -gt 2 ] 2>/dev/null || [ "${m%%.*}" -ge 28 ] 2>/dev/null ||\n'
    '      { echo "minebrew: unsupported: needs glibc >= 2.28, found ${v:-none}" >&2; false; }\n'
    "  fi"
)
# Adds a package through the image's own manager: $1 is its apk and dnf name, $2 its apt name.
_ADD = (
    "  minebrew_add() {\n"
    "    if command -v apk >/dev/null; then apk add --no-cache \"$1\"\n"
    "    elif command -v apt-get >/dev/null; then apt-get update -qq &&\n"
    "      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \"$2\"\n"
    "    elif command -v dnf >/dev/null; then dnf install -y -q \"$1\"\n"
    '    else echo "minebrew: cannot add $1 without apk, apt-get or dnf" >&2; false; fi\n'
    "  }\n"
)


def _has_libs(*names: str) -> str:
    return " && ".join(
        f"ls /lib*/{n} /usr/lib*/{n} /lib/x86_64-linux-gnu/{n} /usr/lib/x86_64-linux-gnu/{n} 2>/dev/null | grep -q ."
        for n in names
    )


# What an install may add to the image, each only when missing: how to tell it is there, then its package names.
_NEEDS = {
    "libstdc++": (_has_libs("libstdc++.so.6", "libgcc_s.so.1"), "libstdc++", "libstdc++6"),
    "bash": ("command -v bash >/dev/null", "bash", "bash"),
}


def ensure(prefix: str, steps: Sequence[str], needs: Sequence[str] = ()) -> str:
    """Wrap install steps into the idempotent snippet: marker check, libc probe, needs, clean prefix, steps, marker."""
    added = [f"{{ {_NEEDS[n][0]} || minebrew_add {_NEEDS[n][1]} {_NEEDS[n][2]}; }}" for n in needs]
    body = " &&\n  ".join([_LIBC, *added, 'rm -rf "$P"', 'mkdir -p "$P"', *steps])
    digest = hashlib.sha256(f"{prefix}\n{body}".encode()).hexdigest()[:16]
    return (
        f"P={shlex.quote(prefix)}\n"
        f'if [ "$(cat "$P/{MARKER}" 2>/dev/null)" != {digest} ]; then\n'
        f"{_ADD if needs else ''}"
        f"  {body} &&\n"
        f'  echo {digest} > "$P/{MARKER}"\n'
        "fi"
    )


def pinned(table: Mapping[str, T], name: str, version: str) -> T:
    """The checksums a table pins for this version, or a clear error for a version it does not know."""
    if version not in table:
        raise ValueError(f"{name} {version} has no pinned sha256 (pinned: {', '.join(table)})")
    return table[version]


def fetch(artifact: Artifact | Mapping[str, Artifact]) -> str:
    """Download to ``$P/.download`` and check its sha256; a ``{"gnu", "musl"}`` map picks the image's build."""
    if isinstance(artifact, Mapping):
        (gu, gs), (mu, ms) = artifact["gnu"], artifact["musl"]
        pick = f'if [ "$libc" = musl ]; then u={mu} s={ms}; else u={gu} s={gs}; fi'
    else:
        pick = f"u={artifact[0]} s={artifact[1]}"
    return f'{pick} && curl -fsSL --retry 3 -o "$P/.download" "$u" && echo "$s  $P/.download" | sha256sum -c - >/dev/null'


def untar(directory: str, strip: int = 0) -> str:
    """Unpack the download into ``$P/<directory>``."""
    flag = f" --strip-components={strip}" if strip else ""
    return f'mkdir -p "$P/{directory}" && tar -xzf "$P/.download" -C "$P/{directory}"{flag} && rm "$P/.download"'


def node() -> list[str]:
    """Node into ``$P/node``, run once so a missing libstdc++ fails the install, not the session."""
    return [fetch(_NODE), untar("node", strip=1), '"$P/node/bin/node" --version >/dev/null']


def npm_package(name: str, version: str) -> str:
    """Install an npm package into ``$P/lib/node_modules`` with the prefix's own npm, ignoring the image's config."""
    return (
        '"$P/node/bin/node" "$P/node/lib/node_modules/npm/bin/npm-cli.js" install --global --prefix "$P" '
        '--ignore-scripts --no-bin-links --no-audit --no-fund --loglevel=error --userconfig=/dev/null '
        f'--registry=https://registry.npmjs.org/ --cache="$P/.npm" {name}@{version} && rm -rf "$P/.npm"'
    )


def uv_python(*packages: str, project: str | None = None, python: str = PYTHON_VERSION) -> list[str]:
    """CPython in ``$P/python`` and ``packages`` in ``$P/venv``, through a uv that is removed afterwards.

    ``project`` is for an agent that ships no package: the source tree ``$P/<project>`` is installed in place, at
    the versions its uv lockfile holds.
    """
    uv = 'UV_CACHE_DIR="$P/.uv/cache" UV_PYTHON_INSTALL_DIR="$P/python" "$P/.uv/uv" --no-config'
    install = (
        f'UV_PROJECT_ENVIRONMENT="$P/venv" {uv} sync --quiet --frozen --no-dev --project "$P/{project}"'
        if project
        else f'{uv} pip install --quiet --python "$P/venv/bin/python" {shlex.join(packages)}'
    )
    return [
        fetch(_UV),
        untar(".uv", strip=1),
        f'{uv} venv --quiet --managed-python --python {python} "$P/venv"',
        install,
        'rm -rf "$P/.uv"',
    ]


def node_launcher(name: str, package: str, entry: str) -> str:
    """``$P/bin/<name>`` runs the package entry on the prefix's Node; npm's own bins would take node from PATH."""
    script = f'#!/bin/sh\\nexec "%s/node/bin/node" "%s/lib/node_modules/{package}/{entry}" "$@"\\n'
    return f"mkdir -p \"$P/bin\" && printf '{script}' \"$P\" \"$P\" > \"$P/bin/{name}\" && chmod +x \"$P/bin/{name}\""


def venv_launcher(name: str) -> str:
    """``$P/bin/<name>`` links the venv's entry point, so ``$P/bin`` holds the agent and nothing else."""
    return f'mkdir -p "$P/bin" && ln -s ../venv/bin/{name} "$P/bin/{name}"'

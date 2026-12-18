# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""One way to name an extension, at every extension point.

A config file picks its dataset reader, harness, runtime backend, trajectory builder and evaluator with a string:

  "pi"                                a built-in name
  "my_package.agents:MyHarness"       a class in an installed package
  "my_project/harness.py:MyHarness"   a class in a file, relative to where mbrew runs

Each extension point owns one ``Registry``: the names it ships with, loaded on first use, and the base class an
extension must have. Nothing is registered at import time, so a backend nobody selects costs nothing.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import sys
import threading
from pathlib import Path
from typing import Generic, TypeVar

T = TypeVar("T")

# One file loads at a time: a second thread would find the module half made. Re-entrant, so a plugin file can
# load another while it loads.
_LOADING = threading.RLock()


def absolute(ref: str) -> str:
    """``ref`` with a file path made absolute, so every process of a run loads the same file."""
    target, colon, name = ref.rpartition(":")
    return f"{Path(target).expanduser().resolve()}:{name}" if colon and target.endswith(".py") else ref


def load(ref: str) -> object:
    """The object ``module:name`` or ``path/file.py:name`` points at."""
    target, _, name = ref.rpartition(":")
    if not target.endswith(".py"):
        return getattr(importlib.import_module(target), name)
    path = Path(target).expanduser().resolve()
    module_name = f"minebrew_plugin_{path.stem}_{hashlib.sha1(str(path).encode()).hexdigest()[:8]}"
    with _LOADING:
        if module_name not in sys.modules:
            spec = importlib.util.spec_from_file_location(module_name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            if str(path.parent) not in sys.path:
                sys.path.append(str(path.parent))  # last, so a helper next to the plugin never shadows a package
            try:
                spec.loader.exec_module(module)
            except BaseException:
                del sys.modules[module_name]
                raise
        return getattr(sys.modules[module_name], name)


class Registry(Generic[T]):
    """The extensions of one kind: built-in names, and anything ``load`` can reach."""

    def __init__(self, kind: str, base: type[T] | None, builtin: dict[str, str]) -> None:
        self.kind = kind  # for error messages: "harness", "evaluator"
        self.base = base  # an extension must subclass it; None takes any callable
        self.builtin = builtin  # name -> "module:name", imported when first asked for

    def names(self) -> list[str]:
        return sorted(self.builtin)

    def resolve(self, ref: str) -> type[T]:
        target = self.builtin.get(ref, ref)
        if ":" not in target:
            raise ValueError(
                f"Unknown {self.kind} {ref!r}. Built in: {', '.join(self.names())}. "
                f'Your own: "package.module:Name" or "path/file.py:Name".'
            )
        try:
            found = load(target)
        except Exception as error:  # a plugin file is user code: it can raise anything while it loads
            raise ValueError(f"Cannot load {self.kind} {ref!r}: {type(error).__name__}: {error}") from error
        if self.base is None:
            if not callable(found):
                raise TypeError(f"{self.kind} {ref!r} is not callable")
        elif not (isinstance(found, type) and issubclass(found, self.base)):
            raise TypeError(f"{self.kind} {ref!r} must be a subclass of {self.base.__name__}")
        return found

# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""A run's config from its TOML files and the overrides typed after them."""

from __future__ import annotations

import difflib
import math
import re
import tomllib
from collections.abc import Iterable, Sequence
from datetime import date, time
from pathlib import Path
from typing import Any, get_args, get_origin

from pydantic import ValidationError

from minebrew.config.check import Machine
from minebrew.config.schema import PLACED, Config, table_of


def merge(base: dict, top: dict) -> dict:
    """``top`` over ``base``, table by table."""
    merged = dict(base)
    for key, value in top.items():
        both_tables = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = merge(merged[key], value) if both_tables else value
    return merged


def _kind(path: Iterable) -> Any:
    """The type the schema declares for a dotted key. ``Any`` where it declares none: a key of a free-form table."""
    kind: Any = Config
    for name in (name for name in path if isinstance(name, str)):  # an index picks one of several like tables
        if model := table_of(kind):
            field = model.model_fields.get(name)
            kind = field.annotation if field else Any
        else:
            table = next((arg for arg in (kind, *get_args(kind)) if get_origin(arg) is dict), None)
            kind = get_args(table)[1] if table else Any
    return kind


def _holds(kind: Any, what: type) -> bool:
    """Whether a key's type is ``what``, an optional ``what`` or a list of them."""
    return kind is what or (get_origin(kind) is not dict and any(_holds(arg, what) for arg in get_args(kind)))


def _value(text: str, kind: Any) -> Any:
    """A word typed for a key of type ``kind``, read as TOML. It stays the text typed when it is no TOML value (a path
    or a model name needs no quotes), and for a key that holds text when TOML reads a number or a bool in it."""
    try:
        value = tomllib.loads(f"value = {text}")["value"]
    except tomllib.TOMLDecodeError:
        return text
    kept = (str, list) if _holds(kind, str) else (bool, int, float, str, list, dict)
    return value if isinstance(value, kept) else text


def _overrides(argv: Sequence[str], files: dict) -> dict:
    """``--actor.adam.lr 1e-6 --ckpt.load_enable`` as tables. A bool key needs no value; several values make a list."""
    typed: list[tuple[str, list[str]]] = []
    for word in argv:
        if word.startswith("--") and len(word) > 2:
            key, given, inline = word[2:].partition("=")
            typed.append((key, [inline] if given else []))
        elif not typed:
            raise SystemExit(f"Expected --table.key before {word!r}")
        else:
            typed[-1][1].append(word)

    tables: dict = {}
    for key, words in typed:
        names = key.split(".")
        kind, table, held = _kind(names), tables, files
        for depth, name in enumerate(names[:-1], 1):
            inside = ".".join(names[:depth])
            held = held.get(name) if isinstance(held, dict) else None
            if isinstance(held, list) and held and isinstance(held[0], dict):
                raise SystemExit(
                    f"--{key}: the files hold {len(held)} [[{inside}]] table(s), and a key typed after them cannot "
                    "say which one it means. Set it in the file."
                )
            table = table.setdefault(name, {})
            if not isinstance(table, dict):
                raise SystemExit(f"--{key} is a key inside {inside}, which an earlier key set to a value. Remove one.")
        if not words and kind is not Any and not _holds(kind, bool):
            raise SystemExit(f"--{key} needs a value")
        values = [_value(word, kind) for word in words]
        # One value typed for a list key is a list: the command line cannot tell the two apart.
        listed = len(values) != 1 or (get_origin(kind) is list and not isinstance(values[0], list))
        value = True if not values else values if listed else values[0]
        if isinstance(earlier := table.get(names[-1]), dict):  # keys typed inside this one before
            if not isinstance(value, dict):
                raise SystemExit(f"--{key} sets a value, and an earlier key is a key inside {key}. Remove one.")
            value = merge(earlier, value)
        table[names[-1]] = value
    return tables


_FREE = {
    "vllm": "An argument of the vLLM engine goes under [vllm.args], by vLLM's own name.",
    "fsdp": "A kernel choice of AutoModel goes under [fsdp.backend].",
}


def _explain(error: ValidationError) -> str:
    lines = []
    for issue in error.errors():
        *path, last = issue["loc"] or ("",)
        where = ".".join(map(str, issue["loc"]))
        if issue["type"] == "extra_forbidden":
            model = table_of(_kind(path))
            close = difflib.get_close_matches(str(last), list(model.model_fields), 1) if model else []
            hint = f" Did you mean {'.'.join(map(str, [*path, close[0]]))}?" if close else ""
            free = _FREE.get(".".join(map(str, path)))  # the library's own key belongs in the table handed to it
            lines.append(f"{where}: no such key.{hint or (f' {free}' if free else '')}")
        elif issue["type"] == "missing":
            lines.append(f"{where}: required, and not set in any file")
        else:
            reason = issue["msg"].removeprefix("Value error, ")
            lines.append(f"{where}: {reason}" if where else reason)
    return "\n".join(f"  {line}" for line in lines)


def build(tables: dict, machine: Machine | None = None) -> Config:
    """Validate merged tables. What is wrong is named by its key, all at once. Defaults that depend on the GPUs
    are derived for ``machine``; without one, the keys they belong to must be set."""
    try:
        return Config.model_validate(tables, context={"machine": machine})
    except ValidationError as error:
        raise SystemExit(f"The config has {error.error_count()} problem(s):\n{_explain(error)}") from None


def load(
    files: Iterable[str | Path], argv: Sequence[str] = (), machine: Machine | None = None, **placed: dict
) -> Config:
    """The files in order, then ``argv``, over ``placed``: what the launcher decides, such as the run's paths."""
    written: dict = {}
    for path in files:
        try:
            tables = tomllib.loads(Path(path).read_text())
        except OSError as error:
            raise SystemExit(f"{path}: {error.strerror}") from None
        except ValueError as error:  # not TOML, or not text
            raise SystemExit(f"{path}: {error}") from None
        written = merge(written, tables)
    written = merge(written, _overrides(argv, written))
    for table, key in sorted(PLACED):
        if isinstance(written.get(table), dict) and key in written[table]:
            raise SystemExit(f"{table}.{key} is placed by --out: remove it from the files and the command line")
    return build(merge(placed, written), machine)


def dumps(tables: dict, prefix: str = "") -> str:
    """Tables as TOML. Unset keys are left out, as TOML has no null."""

    def scalar(value: Any) -> str:
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)  # inf, -inf, nan are TOML
        if isinstance(value, int | float):
            return repr(value)
        if isinstance(value, date | time):
            return value.isoformat()
        if isinstance(value, list | tuple):
            return f"[{', '.join(scalar(item) for item in value)}]"
        if isinstance(value, dict):
            return "{" + ", ".join(f"{bare(key)} = {scalar(item)}" for key, item in value.items() if item is not None) + "}"
        text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return '"' + re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", lambda char: f"\\u{ord(char[0]):04x}", text) + '"'

    def is_tables(value: Any) -> bool:
        return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)

    def bare(key: str) -> str:
        return key if key.replace("-", "").replace("_", "").isalnum() and key.isascii() else scalar(key)

    plain = {k: v for k, v in tables.items() if v is not None and not (isinstance(v, dict) and v) and not is_tables(v)}
    text = "".join(f"{bare(key)} = {scalar(value)}\n" for key, value in plain.items())
    for key, value in tables.items():
        name = f"{prefix}{bare(key)}"
        if isinstance(value, dict) and value:
            body = dumps(value, f"{name}.")
            text += f"\n[{name}]\n{body}" if not body.startswith("\n") else body
        elif is_tables(value):
            text += "".join(f"\n[[{name}]]\n{dumps(item, f'{name}.')}" for item in value)
    return text

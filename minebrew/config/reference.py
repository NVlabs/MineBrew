# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""The config reference, written from the schema: ``mbrew help`` in a terminal, docs/config.md as a page."""

from __future__ import annotations

import argparse
import inspect
import re
import textwrap
import types
from collections.abc import Iterator
from typing import Literal, Union, get_args, get_origin

from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from minebrew.config.schema import PLACED, Config, table_of


def tables(
    model: type[BaseModel] = Config, name: str = "", repeated: bool = False, about: str | None = None
) -> Iterator[tuple[str, type[BaseModel], bool, str | None]]:
    """Every table as (dotted name, class, whether it is always written ``[[name]]``, the description of its key),
    the top level first as ``""``."""
    yield name, model, repeated, about
    for key, field in model.model_fields.items():
        if inner := table_of(field.annotation):
            is_list = get_origin(field.annotation) is list
            yield from tables(inner, f"{name}.{key}".lstrip("."), is_list, field.description)


def _type(annotation) -> str:
    origin, args = get_origin(annotation), get_args(annotation)
    if origin is Literal:
        return " | ".join(f'"{arg}"' for arg in args)
    if origin in (Union, types.UnionType):
        return " | ".join(_type(arg) for arg in args if arg is not type(None))
    if origin is tuple:
        return f"[{', '.join(_type(arg) for arg in args)}]"
    if origin is list:
        return f"[{_type(args[0])}, ...]" if args else "list"
    return {int: "int", float: "float", str: "string", bool: "bool"}.get(annotation, "table")


def _default(field) -> str:
    """A key's default as TOML. Empty for one made at launch."""
    value = field.default_factory() if field.default_factory in (list, dict) else field.default
    if value is PydanticUndefined:
        return "" if field.default_factory else "required"
    if value is None:
        return "unset"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return f'"{value}"'
    return str(list(value) if isinstance(value, tuple) else value)


def _paragraphs(doc: str | None) -> list[str]:
    """A docstring as paragraphs and list items, one line each, with its ``literals`` in single backticks."""
    blocks = re.split(r"\n\s*\n|\n(?=\s*- )", inspect.cleandoc(doc or "").replace("``", "`"))
    return [" ".join(block.split()) for block in blocks if block.strip()]


def keys(model: type[BaseModel], table: str = "") -> Iterator[tuple[str, str, str, list[str]]]:
    """(key, type, default, description) of each key a file may set in ``table`` that is not a table itself."""
    for name, field in model.model_fields.items():
        if not table_of(field.annotation) and (table, name) not in PLACED:
            yield name, _type(field.annotation), _default(field), _paragraphs(field.description)


def _key(key: str, kind: str, default: str, description: list[str]) -> list[str]:
    return [f"  {key} = {default or '...'}    ({kind})", *_wrap(description, "      ")]


def _wrap(paragraphs: list[str], indent: str) -> list[str]:
    lines = []
    for paragraph in paragraphs:
        hang = indent + "  " * paragraph.startswith("- ")
        lines += textwrap.wrap(paragraph, 100, initial_indent=indent, subsequent_indent=hang)
    return lines


def index() -> str:
    """Every table on a line, with the first sentence of what it holds."""
    rows = [
        (f"[[{name}]]" if repeated else f"[{name}]", (_paragraphs(model.__doc__) + _paragraphs(about))[0])
        for name, model, repeated, about in tables()
        if name
    ]
    width = max(len(name) for name, _ in rows)
    return "\n".join(f"  {name:<{width}}  {about.split('. ')[0].rstrip('.')}" for name, about in rows)


def text(only: str) -> str:
    """The reference for a terminal: the table named ``only`` and the tables under it, or the one key it names."""
    blocks = []
    for name, model, repeated, about in tables():
        if name == only or name.startswith(f"{only}."):
            lines = [(f"[[{name}]]" if repeated else f"[{name}]") if name else "top level"]
            lines += _wrap(_paragraphs(model.__doc__) + _paragraphs(about), "  ")
            lines += [line for key in keys(model, name) for line in _key(*key)]
            blocks.append("\n".join(lines))
        blocks += [  # a key named with its table, such as ckpt.open_tasks
            "\n".join([f"[{name}]" if name else "top level", *_key(*key)])
            for key in keys(model, name)
            if key[1] != "table" and f"{name}.{key[0]}".lstrip(".") == only
        ]
        # A free-form table holds the user's own keys, so no class describes it. It prints as its key's description.
        blocks += [
            "\n".join([f"[{only}]", *_wrap(description, "  ")])
            for key, kind, _, description in keys(model, name)
            if kind == "table" and f"{name}.{key}".lstrip(".") == only
        ]
    if not blocks:
        raise SystemExit(f"No table or key {only}. Tables: {', '.join(name for name, *_ in tables() if name)}")
    return "\n\n".join(blocks)


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def markdown() -> str:
    """The reference as the body of docs/config.md."""
    parts = []
    for name, model, repeated, about in tables():
        rows = [
            f"| `{key}` | {_cell(kind)} | {f'`{default}`' if default else ''} | {_cell('<br>'.join(description))} |"
            for key, kind, default, description in keys(model, name)
        ]
        if not rows:
            continue
        heading = f"### `{f'[[{name}]]' if repeated else f'[{name}]'}`" if name else "### Top level"
        table = "\n".join(["| Key | Type | Default | What it does |", "|---|---|---|---|", *rows])
        parts.append("\n\n".join([heading, *_paragraphs(model.__doc__), *_paragraphs(about), table]))
    return "\n\n".join(parts) + "\n"


def main(argv: list[str], usage: str = "") -> None:
    """``mbrew help`` prints ``usage`` and the tables, ``mbrew help <table>`` the keys of one, ``mbrew help
    <table>.<key>`` one key, and ``mbrew help --markdown`` the tables of docs/config.md."""
    parser = argparse.ArgumentParser(prog="mbrew help", description="How to run mbrew, and the keys of a config file.")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("name", nargs="?", help="a table, such as actor or actor.adam, or a key, such as ckpt.open_tasks")
    what.add_argument("--markdown", action="store_true", help="the tables of docs/config.md")
    args = parser.parse_args(argv)
    if args.markdown:
        return print(markdown(), end="")
    if args.name:
        return print(text(args.name.strip("[]")))
    print(usage)
    print("Config tables. `mbrew help <table>` lists the keys of one, `mbrew help <table>.<key>` shows one key.\n")
    print(index())

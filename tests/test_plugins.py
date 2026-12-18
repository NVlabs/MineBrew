from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

from minebrew import plugins
from minebrew.trajectory import BUILDERS
from minebrew.trajectory.builder.base import BaseTrajectoryBuilder

MINE = (
    "from minebrew.trajectory.builder.base import BaseTrajectoryBuilder\n"
    "class Mine(BaseTrajectoryBuilder):\n"
    "    async def build(self, session): ...\n"
)


class DummyBuilder(BaseTrajectoryBuilder):
    async def build(self, session): ...


class NotABuilder:
    pass


REGISTRY = plugins.Registry("builder", BaseTrajectoryBuilder, {"dummy": f"{__name__}:DummyBuilder"})


def test_registry_resolves_a_built_in_name_and_a_module_reference() -> None:
    assert REGISTRY.names() == ["dummy"]
    assert REGISTRY.resolve("dummy") is DummyBuilder
    assert REGISTRY.resolve(f"{__name__}:DummyBuilder") is DummyBuilder


def test_registry_loads_a_class_from_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "mine.py").write_text(MINE)
    monkeypatch.chdir(tmp_path)

    found = REGISTRY.resolve("mine.py:Mine")

    assert found.__name__ == "Mine" and issubclass(found, BaseTrajectoryBuilder)
    assert REGISTRY.resolve(f"{tmp_path}/mine.py:Mine") is found  # one file is one module, however it is named


def test_registry_names_its_built_ins_when_the_name_is_unknown() -> None:
    with pytest.raises(ValueError, match=r"Unknown builder 'missing'\. Built in: dummy\."):
        REGISTRY.resolve("missing")


def test_registry_reports_what_it_cannot_load_as_a_value_error(tmp_path: Path) -> None:
    for ref in ("no_such_package:Builder", f"{__name__}:NoSuchBuilder", f"{tmp_path}/missing.py:Builder"):
        with pytest.raises(ValueError, match="Cannot load builder"):
            REGISTRY.resolve(ref)


def test_registry_rejects_a_class_of_the_wrong_base() -> None:
    with pytest.raises(TypeError, match="must be a subclass of BaseTrajectoryBuilder"):
        REGISTRY.resolve(f"{__name__}:NotABuilder")


def test_registry_without_a_base_takes_any_callable() -> None:
    readers = plugins.Registry("dataset format", None, {"dumps": "json:dumps"})

    assert readers.resolve("dumps") is json.dumps
    assert readers.resolve(f"{__name__}:NotABuilder") is NotABuilder
    with pytest.raises(TypeError, match="dataset format 'math:pi' is not callable"):
        readers.resolve("math:pi")


def test_absolute_anchors_a_file_path_and_nothing_else(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert plugins.absolute("rewards/mine.py:Mine") == f"{tmp_path}/rewards/mine.py:Mine"
    assert plugins.absolute(f"{tmp_path}/mine.py:Mine") == f"{tmp_path}/mine.py:Mine"
    assert plugins.absolute("my_package.builders:Mine") == "my_package.builders:Mine"
    assert plugins.absolute("per_request") == "per_request"


def test_a_plugin_file_that_raises_on_import_is_not_kept(tmp_path: Path) -> None:
    file = tmp_path / "broken.py"
    file.write_text("raise RuntimeError('boom')\n")
    loaded = set(sys.modules)

    with pytest.raises(RuntimeError, match="boom"):
        plugins.load(f"{file}:Mine")

    assert set(sys.modules) == loaded
    file.write_text(MINE)
    assert plugins.load(f"{file}:Mine").__name__ == "Mine"  # the mended file loads: nothing half-made was cached


def test_a_plugin_file_loads_once_however_many_threads_ask_for_it(tmp_path: Path) -> None:
    """The gateway resolves builders in worker threads; the file is still importing when the second one asks."""
    file = tmp_path / "slow.py"
    file.write_text(f"import time\ntime.sleep(0.2)\n{MINE}")
    start, found = threading.Barrier(4), []

    def resolve() -> None:
        start.wait()
        try:
            found.append(REGISTRY.resolve(f"{file}:Mine"))
        except ValueError as error:
            found.append(error)

    threads = [threading.Thread(target=resolve) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(found) == 4 and all(one is found[0] for one in found) and found[0].__name__ == "Mine"


def test_a_plugin_file_may_load_another_while_it_loads(tmp_path: Path) -> None:
    (tmp_path / "inner.py").write_text(MINE)
    outer = tmp_path / "outer.py"
    outer.write_text(f"from minebrew import plugins\nMine = plugins.load({str(tmp_path / 'inner.py:Mine')!r})\n")

    found = []

    thread = threading.Thread(target=lambda: found.append(REGISTRY.resolve(f"{outer}:Mine")), daemon=True)
    thread.start()
    thread.join(5)  # a lock that is not re-entrant would wait for itself

    assert [one.__name__ for one in found] == ["Mine"]


def test_whatever_a_plugin_file_raises_is_reported_with_its_type(tmp_path: Path) -> None:
    file = tmp_path / "needs_key.py"
    file.write_text(f"import os\nKEY = os.environ['NO_SUCH_JUDGE_KEY']\n{MINE}")

    with pytest.raises(ValueError, match=r"Cannot load builder '.*needs_key.py:Mine': KeyError: 'NO_SUCH_JUDGE_KEY'"):
        REGISTRY.resolve(f"{file}:Mine")
    with pytest.raises(ValueError, match="Cannot load builder 'no_such_package:Mine': ModuleNotFoundError: No module"):
        REGISTRY.resolve("no_such_package:Mine")


def test_a_plugin_file_with_a_syntax_error_is_named(tmp_path) -> None:
    (tmp_path / "broken.py").write_text("class Mine(:\n")

    with pytest.raises(ValueError, match="Cannot load builder .*broken.py:Mine"):
        BUILDERS.resolve(f"{tmp_path / 'broken.py'}:Mine")

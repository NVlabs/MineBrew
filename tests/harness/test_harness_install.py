"""The install snippet each preset hands the launch: shape, idempotency and the libc gate."""

import hashlib
import os
import re
import subprocess

import pytest

from minebrew.harness import HARNESSES, AgentSpec, create_harness, install

_INSTALLED = [cls for cls in map(HARNESSES.resolve, HARNESSES.names()) if cls.VERSION]

# A task image is named by the hash of the text it was built from, and this is part of that text: a change
# here renames, and so rebuilds, every task image of every dataset. Change a hash only when that is meant.
_INSTALL_TEXT = {
    "claude_code": "9a91fc61be1b498f",
    "codex": "d53dbaaba478cfee",
    "gemini_cli": "0cfc8c0b8b05679e",
    "hermes": "51f9e74da6e070fd",
    "mini_swe_agent": "638487c64e166aa8",
    "openclaw": "9ef04ba6078e2abd",
    "opencode": "dd405b133f15ea40",
    "opencode_v2": "f72024c1c26abbc0",
    "openhands_sdk": "e476393efe5aef1e",
    "pi": "f8396273f8a49cfb",
    "qwen_code": "6afa9242a35309b8",
}


def _harness(name: str, **settings):
    return create_harness(AgentSpec(harness=name, model_name="openai/policy", settings=settings))


def _sh(script: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["sh", "-c", script], capture_output=True, text=True, env={**os.environ, **env}, check=False)


@pytest.mark.parametrize("cls", _INSTALLED, ids=lambda cls: cls.NAME)
def test_every_snippet_checks_its_marker_first_and_installs_only_under_its_prefix(cls) -> None:
    harness = _harness(cls.NAME)
    snippet = harness.install_command()

    assert harness.prefix == f"/opt/minebrew/{cls.NAME}-{cls.VERSION}"
    assert snippet.startswith(f'P={harness.prefix}\nif [ "$(cat "$P/.minebrew-install" 2>/dev/null)" != ')
    assert snippet.endswith('> "$P/.minebrew-install"\nfi')
    assert snippet.count('rm -rf "$P" &&') == 1
    assert all(target.startswith("$P/") for target in re.findall(r'> "([^"]+)"', snippet))
    assert "PATH=" not in snippet and "$HOME" not in snippet


@pytest.mark.parametrize("cls", _INSTALLED, ids=lambda cls: cls.NAME)
def test_the_default_install_text_is_the_one_task_images_were_built_from(cls) -> None:
    text = _harness(cls.NAME).install_command()
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == _INSTALL_TEXT[cls.NAME]


def test_a_version_setting_moves_the_prefix_and_the_marker() -> None:
    default, bumped = _harness("pi"), _harness("pi", version="1.6.1")

    assert bumped.prefix == "/opt/minebrew/pi-1.6.1"
    assert "@earendil-works/pi-coding-agent@1.6.1" in bumped.install_command()
    assert default.install_command().splitlines()[1] != bumped.install_command().splitlines()[1]


@pytest.mark.parametrize("name", ["claude_code", "codex", "hermes", "opencode", "opencode_v2"])
def test_binary_presets_refuse_a_version_without_a_pinned_checksum(name) -> None:
    with pytest.raises(ValueError, match="no pinned sha256"):
        _harness(name, version="0.0.1").install_command()


def test_shell_installs_nothing() -> None:
    shell = create_harness(AgentSpec(harness="shell", custom_shell={"command": "true"}))
    assert shell.install_command() is None


def test_the_snippet_installs_once_and_a_failed_install_leaves_no_marker(tmp_path) -> None:
    prefix, runs = tmp_path / "agent", tmp_path / "runs"
    good = install.ensure(str(prefix), [f"echo run >> {runs}", 'touch "$P/agent"'])
    broken = install.ensure(str(prefix), ['touch "$P/partial"', "false", 'touch "$P/never"'])

    assert [_sh(good).returncode, _sh(good).returncode] == [0, 0]
    assert runs.read_text() == "run\n"  # the second run found its marker
    assert _sh(broken).returncode != 0
    assert sorted(path.name for path in prefix.iterdir()) == ["partial"]
    assert _sh(f"{broken}\necho after").stdout == "after\n"  # the snippet composes with what follows
    assert not (prefix / install.MARKER).exists()


def test_glibc_older_than_2_28_is_rejected_before_anything_is_touched(tmp_path) -> None:
    (tmp_path / "bin").mkdir()
    getconf = tmp_path / "bin" / "getconf"
    getconf.write_text("#!/bin/sh\necho glibc 2.27\n")
    getconf.chmod(0o755)

    result = _sh(install.ensure(str(tmp_path / "agent"), ["true"]), PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    assert result.returncode != 0
    assert "minebrew: unsupported: needs glibc >= 2.28, found 2.27" in result.stderr
    assert not (tmp_path / "agent").exists()


def test_node_launcher_runs_the_entry_on_the_prefix_node(tmp_path) -> None:
    prefix = tmp_path / "agent"
    _sh(install.ensure(str(prefix), [install.node_launcher("pi", "@scope/pi", "dist/cli.js")]))

    launcher = prefix / "bin" / "pi"
    assert launcher.read_text() == f'#!/bin/sh\nexec "{prefix}/node/bin/node" "{prefix}/lib/node_modules/@scope/pi/dist/cli.js" "$@"\n'
    assert os.access(launcher, os.X_OK)

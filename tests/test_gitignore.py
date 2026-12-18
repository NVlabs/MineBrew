"""The .gitignore hides the private folders of a checkout and no file a package could hold."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = [
    "minebrew/core/__init__.py",
    "minebrew/exp/a.py",
    "minebrew/runtime/tmpfs.py",
    "tests/test_tmpdir.py",
    "docs/images/board.png",
    "examples/.env.example",
    "examples/skill2env/recipe/slurm/slurm.env.example",
]
PRIVATE = ["_tmp/", "_asset/", "_proposal/", "_summary/", "_reference/", "data/", "outputs/", "metaskill/"]
PRIVATE += ["examples/.env", "examples/.env.local", "examples/slurm.env", "examples/server.key", "examples/id.pem"]


@pytest.mark.skipif(not shutil.which("git"), reason="git is not installed")
def test_private_folders_are_ignored_and_package_files_are_not(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    shutil.copy(ROOT / ".gitignore", tmp_path)

    ignored = subprocess.run(["git", "check-ignore", *PACKAGE, *PRIVATE], cwd=tmp_path, capture_output=True, text=True)

    assert ignored.stdout.split() == PRIVATE

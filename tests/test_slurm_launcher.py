"""The example's Slurm launcher, run as a job with stand-ins for srun, ray, python and mbrew."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "examples/skill2env/recipe/slurm/mbrew.sbatch"
# srun runs the head's command and leaves the workers out. python answers Ray's node count and starts no watchdog.
STAND_INS = {
    "srun": 'until [ "$1" = bash ]; do [[ $1 != --exclude=* ]] || exit 0; shift; done; exec "$@"',
    "python": '[ "$1" != -c ] || echo "$SLURM_JOB_NUM_NODES"',
    "hostname": "echo node7.cluster.example",
    "getent": "echo 10.0.0.7 node7",
    "ray": "",
    "mbrew": "",
    "buildah": "",
}


@pytest.fixture
def launch(tmp_path):
    """Runs the launcher from tmp_path as a one-node job and returns the lines its commands were called with."""
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in STAND_INS.items():
        (commands / name).write_text(f'#!/bin/bash\necho "{name} $*" >> "$SLURM_SUBMIT_DIR/calls"\n{body}\n')
        (commands / name).chmod(0o755)
    (tmp_path / "slurm.env").write_text("IMAGE=minebrew.sqsh\nMOUNTS=/lustre:/lustre\n")
    job = {"SLURM_SUBMIT_DIR": tmp_path, "SLURM_JOB_ID": "42", "SLURM_JOB_NUM_NODES": "1", "SLURM_CPUS_ON_NODE": "8"}

    def launch(*words: str, **slurm: str) -> list[str]:
        env = {"PATH": f"{commands}:/usr/bin:/bin", **job, **slurm}
        done = subprocess.run(["bash", LAUNCHER, *words], env=env, cwd=tmp_path, capture_output=True, timeout=30)
        assert done.returncode == 0, done.stderr.decode()
        return (tmp_path / "calls").read_text().splitlines()

    return launch


@pytest.mark.parametrize(
    ("command", "slurm", "words"),
    [
        ("train", {"SLURM_JOB_END_TIME": "1800000000"}, "train --recipe r.toml --train.stop_at 1800000000"),
        ("train", {}, "train --recipe r.toml"),  # Slurm before 23.02 does not say when the job ends
        ("rollout", {"SLURM_JOB_END_TIME": "1800000000"}, "rollout --recipe r.toml"),
    ],
)
def test_a_train_job_is_told_when_to_stop_where_slurm_says_when_it_ends(launch, command, slurm, words):
    assert f"mbrew {words}" in launch(command, "--recipe", "r.toml", **slurm)


@pytest.mark.parametrize(
    ("out", "folder"),
    [
        ([], "outputs/memwatch/42"),
        (["--out", "runs/a"], "runs/a/memwatch"),
        (["--out=runs/a"], "runs/a/memwatch"),
        (["--out="], "outputs/memwatch/42"),  # mbrew takes an empty --out as the default folder
    ],
)
def test_the_memory_log_goes_to_the_folder_given_with_out(launch, tmp_path, out, folder):
    watchdog = f"python -m minebrew.runtime.memwatch {tmp_path}/{folder}/node7.cluster.example.log"
    assert watchdog in launch("rollout", *out)


@pytest.mark.parametrize(("slurm", "name"), [({"SLURMD_NODENAME": "node7"}, "node7"), ({}, "node7.cluster.example")])
def test_srun_is_given_the_head_by_the_name_slurm_knows_it_by(launch, slurm, name):
    calls = launch("rollout", SLURM_JOB_NUM_NODES="2", **slurm)

    for nodes in (f"--nodes=1 --nodelist={name} bash", f"--nodes=1 --exclude={name} bash"):
        assert any(call.startswith("srun") and nodes in call for call in calls)

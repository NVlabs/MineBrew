# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""mbrew: train an agent from three TOML files: a harness, a dataset and a recipe.

  mbrew train   --harness h.toml --data d.toml --recipe r.toml
  mbrew rollout --harness ... --data ... --recipe ...    sessions only, nothing is trained
  mbrew board   outputs/              the dashboard of every run under a folder
  mbrew doctor  [the three files]     what this machine has, and what a run of those files would miss
  mbrew help    [table]               this text and the config tables, or every key of one table with its default

The files are merged in that order, so a later one wins. A key may also follow them and wins over the files:
--actor.adam.lr 1e-6, --ckpt.load_enable, --runtime.backend docker. A key inside a list of tables, such as an
[[agent]] pool, is refused there: set it in the file. With --dry-run the resolved config is printed and nothing
starts. examples/ has a set of files to start from.
"""

import argparse
import os
import resource
import sys
from pathlib import Path

from minebrew import config, doctor
from minebrew.doctor import FILES, OPEN_FILES, TWO_TASK_SOURCES


def _file(path: str) -> Path:
    if not Path(path).is_file():
        raise argparse.ArgumentTypeError(f"no such file: {path}")
    return Path(path)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="mbrew", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, summary in (("train", "roll out and train"), ("rollout", "run and save the sessions, train nothing")):
        keys = (
            "A config key may follow as --table.key value and wins over the files; `mbrew help` lists them. "
            "A key inside a list of tables, such as an [[agent]] pool, is refused there: set it in the file."
        )
        run = commands.add_parser(command, help=summary, epilog=keys, allow_abbrev=False)
        for name, content in FILES.items():
            run.add_argument(f"--{name}", required=True, type=_file, metavar="TOML", help=content)
        run.add_argument(
            "--out", metavar="DIR", help="run directory (default: outputs/<command>/<data>-<harness>-<recipe>)"
        )
        run.add_argument("--dry-run", action="store_true", help="print TOML with common credential fields masked and exit")
    commands.add_parser("board", help="serve the runs under a directory", add_help=False)
    commands.add_parser("doctor", help="check that this machine can run", add_help=False)
    commands.add_parser("help", help="how to run mbrew, and the config keys of a table", add_help=False)
    args, extra = parser.parse_known_args(argv)
    if args.command == "board":
        from minebrew.board.__main__ import main as board

        return board(extra)
    if args.command == "doctor":
        raise SystemExit(doctor.main(extra))
    if args.command == "help":
        from minebrew.config import reference

        return reference.main(extra, __doc__)
    launch(args, extra)


def launch(args, extra: list[str]) -> None:
    name = "-".join(getattr(args, file).stem for file in ("data", "harness", "recipe"))
    out = Path(args.out or f"outputs/{args.command}/{name}").resolve()
    placed = {
        "data": {"task_dataset": f"{out}/tasks.jsonl"},
        "rollout": {"save_dir": f"{out}/rollouts"},
        "ckpt": {"path": f"{out}/state", "output_dir": f"{out}/hf"},
        "board": {"dir": str(out)},
    }
    only = ["--rollout.only"] if args.command == "rollout" else []
    files = [getattr(args, file) for file in FILES]
    cfg = config.load(files, [*extra, *only], config.Machine(*doctor.machine()), **placed)
    if cfg.dataset and cfg.data.task_dataset != placed["data"]["task_dataset"]:
        raise SystemExit(f"{TWO_TASK_SOURCES.format(cfg.data.task_dataset)} Remove one of the two.")
    cfg.data.task_dataset = str(Path(cfg.data.task_dataset).absolute())  # workers on other nodes read it too
    if args.dry_run:
        return print(config.dumps(config.redacted(cfg.model_dump())), end="")
    if not cfg.rollout.only and not cfg.ckpt.load_enable and Path(cfg.ckpt.path, "_actor").exists():
        print(
            f"[mbrew] {cfg.ckpt.path} holds a checkpoint, and this run starts at step 0 in the same folder. "
            "Add --ckpt.load_enable to resume from it, or --out DIR for a folder of its own.",
            file=sys.stderr,
        )

    for key, value in {**config.ENV, **cfg.env}.items():
        os.environ.setdefault(key, value)
    sys.stdout.reconfigure(line_buffering=True)
    from minebrew import datasets

    # A wrong key stopped the run above; a wrong harness, reward or task stops it here, before the engines load.
    if cfg.dataset:
        tasks = datasets.load(cfg.task_tables, cfg.data.max_samples)
        datasets.write_jsonl(tasks, cfg.data.task_dataset)
    elif Path(cfg.data.task_dataset).is_file():
        tasks = datasets.read_jsonl(cfg.data.task_dataset, cfg.data.max_samples)
        datasets.check(tasks)
    else:
        raise SystemExit("Nothing to run: add a [dataset] table, or point data.task_dataset at a file of tasks")
    rollout, train = cfg.rollout, cfg.train
    if not rollout.only:
        # The trainer's own count of steps (prepare_datasets). With none it would load every model and train nothing.
        if train.steps_per_rollout:
            steps, size = len(tasks) // rollout.batch_size, "rollout.batch_size"
        else:
            steps, size = len(tasks) * rollout.n_samples_per_task // train.batch_size, "train.batch_size"
        if not steps:
            raise SystemExit(f"{len(tasks)} task(s) do not fill one training step. Lower {size}, or run more tasks.")

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft < OPEN_FILES:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (OPEN_FILES, hard))
        except ValueError:
            raise SystemExit(f"A run needs {OPEN_FILES} open files; this shell allows {hard} (ulimit -n)") from None
    from minebrew.run import run

    run(cfg)

# CLI reference

`mbrew` has five commands. Inside the MineBrew container it is on the path.

| Command | Does |
|---|---|
| [`mbrew train`](#mbrew-train) | Rolls out and trains |
| [`mbrew rollout`](#mbrew-rollout) | Runs and saves the sessions, trains nothing. This is how a model is evaluated |
| [`mbrew doctor`](#mbrew-doctor) | Checks the machine, or one run on it, and starts nothing |
| [`mbrew board`](#mbrew-board) | Serves the dashboard of saved runs |
| [`mbrew help`](#mbrew-help) | Prints the commands and the config keys |

## `mbrew train`

```bash
mbrew train --harness h.toml --data d.toml --recipe r.toml
```

| Flag | Takes | Meaning |
|---|---|---|
| `--harness` | a TOML file, required | The agent and the sandbox its tasks run in |
| `--data` | a TOML file, required | The dataset and how its tasks are graded |
| `--recipe` | a TOML file, required | The model, the algorithm, batch sizes and GPU layout |
| `--out` | a folder | The run folder. The default is `outputs/train/<data>-<harness>-<recipe>`, from the file names |
| `--dry-run` | | Prints the resolved config as TOML and exits. Common credential fields show as `***` |
| `--<table>.<key>` | a value | Sets one config key. See [Overrides](#overrides) |

- The three files are merged in the order harness, data, recipe. A later file wins.
- Relative paths start in the folder where you run `mbrew`.
- Add `--ckpt.load_enable` to resume from the latest checkpoint in the run folder. Without it, a launch into a
  folder that holds a checkpoint starts at step 0 and prints a warning.
- The launch stops before any model loads when a key is wrong, a plugin does not load, or the tasks do not fill
  one training step.

[Core concepts](concepts.md#what-a-launch-does-in-order) lists what a launch does, stage by stage.

## `mbrew rollout`

```bash
mbrew rollout --harness h.toml --data d.toml --recipe r.toml
```

- Takes the flags of `mbrew train`. The default run folder is `outputs/rollout/<data>-<harness>-<recipe>`.
- Runs the tasks and loads no trainer, so one GPU is enough.
- Ends with one line: the sessions by status and the mean reward of the graded ones.
- Launched again on the same folder, it skips the tasks that have a saved session, unless it ended in `ERROR`.
- Add `--actor.model_name_or_path <folder>` to evaluate another model, such as the `hf/` folder of a training run.

## `mbrew doctor`

```bash
mbrew doctor
```

```bash
mbrew doctor --harness h.toml --data d.toml --recipe r.toml
```

Alone, it checks the machine: CPU and memory, GPUs, driver, Docker, Apptainer, the installed stack, open files and disk. With the three files, it also
checks that this machine can run them: the config, the plugins, missing task images, GPU counts and memory.
Nothing is built or started.

| Flag | Meaning |
|---|---|
| `--harness`, `--data`, `--recipe` | The run to check. All three, or none |
| `--<table>.<key>` | The overrides the run will have, as `mbrew train` takes them |
| `--out` | Read as `mbrew train` reads it. A check writes nothing |
| `--nodes` | The number of nodes the run will have, each taken to hold what this one does. For a Slurm job |
| `--path` | A folder whose free space matters, such as the one task images go to. May repeat |
| `--json` | The facts and the checks as JSON, for a script or an agent |

- Add `--rollout.only` to check the files for `mbrew rollout`.
- The last line is `Ready to brew.`, or the number of things to fix. The exit code is 0 or 1 to match.
- The machine checks use the standard library only, so `python3 minebrew/doctor.py` runs before anything is
  installed.

## `mbrew board`

```bash
mbrew board outputs/
```

Serves the Board for the run folders it is given, or the runs found up to two levels below them. The folders
are scanned again while the page is open, so a run started later shows up.

| Flag | Default | Meaning |
|---|---|---|
| `--port` | `6006` | The port to serve on |
| `--host` | `0.0.0.0` | The address to bind. Use `127.0.0.1` on a shared machine |

A training run starts its own Board, so this command is for saved runs. Anyone who can reach the page can
read sessions and delete runs.

## `mbrew help`

```bash
mbrew help
```

| Form | Prints |
|---|---|
| `mbrew help` | The commands and the list of config tables |
| `mbrew help rollout` | Every key of one table, with its type and default |
| `mbrew help rollout.batch_size` | One key |
| `mbrew help --markdown` | The tables of the [config reference](config.md) |

## Overrides

A config key may follow the three files on the command line. It wins over the files.

```bash
mbrew train --harness h.toml --data d.toml --recipe r.toml \
  --actor.adam.lr 1e-6 --rollout.batch_size 16 --ckpt.load_enable
```

- The name is the table and the key, joined by dots: `[actor.adam] lr` is `--actor.adam.lr`.
- A switch needs no value: `--ckpt.load_enable` turns it on, `--algo.dynamic_filtering_enable false` turns one off.
- A key inside a list of tables, such as an `[[agent]]` pool, is refused. Set it in the file.
- `mbrew train`, `mbrew rollout` and `mbrew doctor` take the same overrides.

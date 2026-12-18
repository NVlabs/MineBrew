# Installation and quick start

MineBrew ships as one Docker image. This page takes a workstation from a fresh checkout to a training run:
[Skill2Env-lite](https://hub.harborframework.com/datasets/skill2env/skill2env) tasks, the pi agent and Qwen3.5-9B.
For a cluster, see [Run on Slurm](slurm.md).

## What you need

| | |
|---|---|
| Host | Linux x86_64 with Docker and the NVIDIA Container Toolkit |
| GPUs | NVIDIA, A100 or newer. Two or more to train, one to evaluate. The example recipe uses eight |
| Disk for MineBrew | 46 GB for the image |
| Disk for the example | 19 GB for the model, about 270 GB for task images, about 300 GB for checkpoints |

## Install

```bash
git clone https://github.com/NVlabs/MineBrew && cd MineBrew
```

```bash
docker pull ghcr.io/billxbf/minebrew:cu13
```

```bash
docker run -d --name minebrew --gpus all --privileged --ipc host --ulimit nofile=65536:65536 \
  -p 127.0.0.1:6006:6006 -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:$PWD" -w "$PWD" \
  ghcr.io/billxbf/minebrew:cu13
```

```bash
docker exec -i -w "$PWD" minebrew mbrew doctor                    # ends with: Ready to brew.
```

`mbrew doctor` lists what the machine has and prints a fix next to each thing that is missing.

| Part of the command | Why |
|---|---|
| `--privileged`, the Docker socket | The container builds task images and starts a sandbox for every session |
| `--ipc host`, `--ulimit nofile` | Training and a few hundred sessions at once need shared memory and open files |
| `-p 127.0.0.1:6006:6006` | The Board, reachable from this host only |
| `-v "$PWD:$PWD" -w "$PWD"` | The checkout sits at the same path inside, so `examples/`, `data/` and `outputs/` are shared |

- Use a trusted host. The container runs with `--privileged` and access to the host Docker socket.
- Keep the Board on localhost. Anyone who can reach it can read sessions and delete runs.
- Mount datasets and checkpoints that live elsewhere at the same paths, with `-v /path:/path`.
- To reuse Hugging Face downloads, add `-v "$HOME/.cache/huggingface:/root/.cache/huggingface"`.

### Tags

| Tag | Is |
|---|---|
| `cu13` | The latest release, for CUDA 13 |
| `<version>-cu13`, such as `0.2.1-cu13` | One release. Pin this one for a run you want to repeat |

### Build the image yourself

Only to change the image. It takes about an hour.

```bash
docker build -f dockerfile/Dockerfile -t minebrew:cu13 .
```

Start the container from `minebrew:cu13` in place of the pulled image.

## Quick start

1. Download the tasks. On the host, at the root of the checkout:

   ```bash
   uv tool install harbor                              # the Harbor CLI, once; `pip install harbor` works too
   harbor download skill2env/skill2env-lite -o data    # 1,508 tasks, into data/skill2env-lite/
   ```

2. Open a shell in the container.

   ```bash
   docker exec -it -w "$PWD" minebrew bash
   ```

3. Check the run. The same three files, given to `mbrew doctor`: GPUs, missing task images, memory.

   ```bash
   mbrew doctor \
     --harness examples/skill2env/harness/pi.toml \
     --data    examples/skill2env/data/harbor_s2elite.toml \
     --recipe  examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml
   ```

4. Try one small step first. It builds eight task images and needs about 140 GB for its checkpoint and exports.

   ```bash
   mbrew train \
     --harness examples/skill2env/harness/pi.toml \
     --data    examples/skill2env/data/harbor_s2elite.toml \
     --recipe  examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml \
     --data.max_samples 8 --rollout.batch_size 4 --rollout.n_samples_per_task 4 \
     --train.max_steps 1 --algo.dynamic_filtering_enable false --out outputs/trial
   ```

5. Train. The first launch builds all 1,508 task images, which takes a few hours. Later launches reuse them.

   ```bash
   mbrew train \
     --harness examples/skill2env/harness/pi.toml \
     --data    examples/skill2env/data/harbor_s2elite.toml \
     --recipe  examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml
   ```

| File | Answers |
|---|---|
| `--harness` | Which agent, and the sandbox its tasks run in |
| `--data` | Which tasks, how a session is scored, how long it may take |
| `--recipe` | Which model, the algorithm and batch sizes. The GPU split follows from the machine |

The [Skill2Env example](../examples/skill2env/README.md) lists the other agents, datasets and models it ships.

## Watch it on the Board

A run starts its dashboard before the models load. Open [127.0.0.1:6006](http://127.0.0.1:6006) on the Docker host.

<p align="center">
  <img src="../assets/board.gif" alt="A training run on the Board, replayed fast" width="820">
</p>

The clip is a real run, replayed 8,400 times faster: Qwen3.5-9B on Skill2Env-lite with the
[four-agent pool](../examples/skill2env/harness/open_fusion.toml), 45 steps in 42 hours, mean reward 0.47 to 0.62.

- The curves fill in step by step: reward, pass rate, KL, timing and GPU load.
- Each step lists the sessions it trained on. Open one to read the conversation and its reward.
- `mbrew board outputs/` serves every saved run under a folder, side by side.

## After the first run

| To | Do |
|---|---|
| Resume a stopped run | Run the same command with `--ckpt.load_enable` |
| Find the trained model | Look in `hf/` inside the run folder, `outputs/train/harbor_s2elite-pi-reinforcek_qwen35_9b` |
| Evaluate a model | Replace `mbrew train` with `mbrew rollout`. Add `--actor.model_name_or_path <run folder>/hf` for a trained one |
| See every resolved value | Add `--dry-run` |
| Keep a run going after logout | Start it under `nohup` and send its output to a log file |

## Where next

- [Core concepts](concepts.md): the loop, a session, the run folder.
- [Plugins](plugins.md): your own agent, tasks and reward.
- [Config reference](config.md) and [CLI reference](cli.md).

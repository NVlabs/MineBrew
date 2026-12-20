# Skill2Env

[Skill2Env](https://hub.harborframework.com/datasets/skill2env/skill2env) is a set of terminal tasks made from
open-source Agent Skills. Each task brings its own tests, and the test score is the reward. This example trains
Qwen and Muse Glimmer models on it with [REINFORCE-K](../../docs/algorithms/reinforce_k_recipe.md).

In our run, Qwen3.5-9B on Skill2Env-lite went from a mean reward of 0.47 to 0.62 in 45 steps.

## <img height="16" src="https://octicons-col.vercel.app/zap/76B900">&nbsp;Run

[Install MineBrew](../../docs/quickstart.md#install), then download the tasks on the host, at the repo root:

```bash
uv tool install harbor && harbor download skill2env/skill2env-lite -o data
```

Open a shell in the container (`docker exec -it -w "$PWD" minebrew bash`) and train:

```bash
mbrew train \
  --harness examples/skill2env/harness/pi.toml \
  --data examples/skill2env/data/harbor_s2elite.toml \
  --recipe examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml
```

- The recipe uses eight GPUs: four serve the model, four train it.
- The first launch builds 1,508 task images. Allow a few hours and about 270 GB.
- Watch the run on the [Board](http://127.0.0.1:6006). The model lands in `hf/` inside the run folder.
- Switch `train` to `rollout` to evaluate. Add `--ckpt.load_enable` to resume.

The [quick start](../../docs/quickstart.md#quick-start) has a one-step trial to run first.

## <img height="16" src="https://octicons-col.vercel.app/file-directory/76B900">&nbsp;The files

Pick one file per flag.

| Flag | File | What it is |
|---|---|---|
| `--harness` | `harness/pi.toml` | pi |
| | `harness/hermes.toml` | Hermes |
| | `harness/opencode.toml` | OpenCode |
| | `harness/codex.toml` | Codex CLI |
| | `harness/open_fusion.toml` | All four as one pool. Each task draws one at random |
| `--data` | `data/harbor_s2elite.toml` | Skill2Env-lite: 1,508 tasks sized for small models |
| | `data/harbor_s2e.toml` | Skill2Env: all 7,496 tasks |
| | `data/harbor_s2ev3.toml` | Template for your own tasks with Agent Skills, on a [squared reward](rewards.py) |
| `--recipe` | `recipe/workstation/reinforcek_qwen35_9b.toml` | Qwen3.5-9B on one 8-GPU machine |
| | `recipe/workstation/reinforcek_qwen4_35a3b.toml` | Qwen4-35B-A3B on one 8-GPU machine |
| | `recipe/slurm/reinforcek_muse_glimmer_32h200.toml` | Muse Glimmer 1.5 (30B) on 4 Slurm nodes |
| | `recipe/slurm/reinforcek_qwen38_27b.toml` | Qwen3.8-27B on 32 Slurm nodes |
| | `recipe/slurm/reinforcek_qwen4_35a3b_128h200.toml` | Qwen4-35B-A3B on 16 Slurm nodes |
| | `recipe/slurm/reinforcek_qwen4_35a3b_32h200.toml` | Qwen4-35B-A3B on 4 Slurm nodes |

## <img height="16" src="https://octicons-col.vercel.app/server/76B900">&nbsp;On Slurm

Set up the cluster once as in [Running on Slurm](../../docs/slurm.md), then send the job from the checkout:

```bash
sbatch -A <account> -p <partition> -t <time> examples/skill2env/recipe/slurm/mbrew.sbatch train \
  --harness examples/skill2env/harness/pi.toml \
  --data examples/skill2env/data/harbor_s2e.toml \
  --recipe examples/skill2env/recipe/slurm/reinforcek_qwen38_27b.toml
```

The launcher asks for 32 nodes of eight GPUs. For the other recipes, pass `--nodes 16` or `--nodes 4` to `sbatch`.

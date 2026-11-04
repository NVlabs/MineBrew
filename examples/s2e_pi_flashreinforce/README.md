# Group FlashREINFORCE on Skill2Env tasks

Train pi on [skill2env/skill2env](https://hub.harborframework.com/datasets/skill2env/skill2env) from Harbor Hub: terminal tasks converted from open-source Agent Skills, each graded by its own verifier.

## Scope

| Settings | Default |
|---|---|
| Agent harness | pi@1.4.0 (baked into each task image), thinking `medium`, compact@64k |
| Base model | Qwen3.8-27B |
| Task type | Harbor tasks from `skill2env/skill2env` |
| Trace build | `prefix_merging_exclude_compaction_pi`: prefix merging, dropping pi summarization subagent|
| Evaluator | `harbor` raw harbor reward by running `tests/test.sh` |
| Recipe | Dr. GRPO group-mean baseline + dynamic sampling + seq-level KL gate,  |
| Async | async + partial rollout, async_step = 1 |
| Hardware | 8 B200: 4 vLLM (TP1) + 4 FSDP (CP4) with CPU offload |
| Runtime | Local （Apptainer or Docker） |

## Training settings

| Setting | Default | Flag |
|---|---|---|
| Rollouts per prompt (group size) | 16 | `rollout.n_samples_per_prompt` |
| Prompts per batch | 64 | `rollout.batch_size` |
| Max concurrency (in prompts) | 8 | `rollout.vllm_generate_batch_size` |
| Session timeout (s) | 5400 | `rollout.session_timeout` |
| Learning rate / scheduler | 4e-6 / cosine to x0.25 | `actor.adam.lr` / `actor.lr_scheduler`, `actor.min_lr_ratio` |
| Seq KL gate | 0.01 | `actor.flash_kl_threshold` |
| Dynamic filtering range | (0, 1) | `algo.dynamic_filtering_range` |
| vLLM max context / max generated tokens | 131072 / 32768 | `data.max_len` / `rollout.max_new_tokens` |
| Training context cap | 65536 | `data.train_max_len` |
| Sampling | temperature 1.0, top-p 1.0 | `rollout.temperature`, `rollout.top_p` |
| Async step (batch ahead training | 1  | `train.async_queue_size` |
| Epochs | 1 | `train.num_episodes` |
| Save steps | 10 steps | `ckpt.save_steps` |
| Resume | 0 | `ckpt.load_enable` |

## Run

Download the dataset from Harbor Hub: 7,496 tasks, about 7 GB, in `data/skill2env/<task>/` (about 4 minutes):
```bash
harbor download skill2env/skill2env -o data
```
Build the task images and the training records:
```bash
export SAVE_ROOT="$PWD/outputs/s2e_pi_flashreinforce" MODEL_PATH=/path/to/Qwen3.8-27B
PYTHONPATH=. python3 examples/s2e_pi_flashreinforce/prepare.py \
  --dataset-dir data/skill2env --image-dir data/sif --output "$SAVE_ROOT/train_tasks.jsonl" --build-missing
```
No Apptainer on the node? Swap `--image-dir data/sif` for `--runtime docker`; images stay in the local Docker store.
Launch training:
```bash
bash examples/s2e_pi_flashreinforce/train_rl.sh
```

- Watch training on the Board at port 6006. `python -m board outputs/` brings it back later.
- `prepare.py`: `--task` / `--max-tasks` pick a subset; `--memory-mb` (16384) caps tasks without `memory_mb`; `--skip-image-check` skips the image preflight.
- After a hard kill: `apptainer instance list | grep polar-<run id>`, or `docker ps -a --filter label=polar.run=<run id>` (the id is printed as `[rollout] run <id>`).

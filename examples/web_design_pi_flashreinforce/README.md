# Web design skills with pi and group FlashREINFORCE

Train a personal agent to use five web-design Agent Skills. Every task is a front-end request a real user would send, built from the skill with skill2env. During training the agent has the original skill loaded, and the task's own verifier grades the result against that skill.

## Data

The 50 tasks are already in `tasks/`. To build them again or from other skills:

1. **Pick skills.** `skills/` holds five MIT-licensed web-design skills from wondelai:

   | Skill | What it covers |
   |---|---|
   | `microinteractions` | Triggers, feedback, loading and progress, toasts, state |
   | `refactoring-ui` | Visual hierarchy, spacing, color, dark mode, forms, data display |
   | `top-design` | Editorial layout, motion, art direction, image and font delivery |
   | `ux-heuristics` | Nielsen and Krug reviews, accessibility, dark patterns, localization |
   | `web-typography` | Type choice and pairing, readability, font loading, OpenType |

2. **Generate.** One Codex planner per skill picks about 10 everyday requests, then one Codex creator per request builds the task. Needs Docker, Codex signed in (`codex login`) and internet. It took about 80 minutes at `-j 16`.

   ```bash
   python -m skill2env examples/web_design_pi_flashreinforce/skills -n 10 -j 16 \
     -o examples/web_design_pi_flashreinforce/tasks
   ```

3. **Check.** A task is kept only if the reference solution scores 1 and the untouched workspace scores 0, run offline. All 50 passed. Planner proposals and creator transcripts go to `.skill2env/runs/<run id>/`.

Each task has the user's message (`instruction.md`), their project (`environment/`), a verifier (`tests/`), a reference solution and a copy of the skill (`skill/`, kept outside the image). About two thirds are fix-or-build requests, a quarter are scored reviews, and the rest pick one of several options.

## Scope

| Settings | Default |
|---|---|
| Agent harness | pi@1.4.0 (baked into each task image), thinking `medium`, compact@64k |
| Skill | The task's own skill, listed in pi's system prompt for the agent to read |
| Base model | Qwen3.8-27B |
| Task type | 50 skill2env web-design tasks, 10 per skill |
| Trace build | `prefix_merging_exclude_compaction_pi`: prefix merging, dropping pi summarization subagent|
| Evaluator | `harbor` raw harbor reward by running `tests/test.sh` |
| Recipe | Dr. GRPO group-mean baseline + dynamic sampling + seq-level KL gate |
| Async | async + partial rollout, async_step = 2 |
| Hardware | 8 B200: 4 vLLM (TP1) + 4 FSDP (CP4) with CPU offload |
| Runtime | Local (Apptainer or Docker) |

## Training settings

| Setting | Default | Flag |
|---|---|---|
| Rollouts per prompt (group size) | 16 | `rollout.n_samples_per_prompt` |
| Prompts per batch | 8 | `rollout.batch_size` |
| Max concurrency (in prompts) | 8 (128 sessions) | `rollout.vllm_generate_batch_size` |
| Session timeout (s) | 2700 | `rollout.session_timeout` |
| Learning rate / scheduler | 2e-6 / 3% warmup, cosine to x0.25 | `actor.adam.lr` / `actor.lr_warmup_ratio`, `actor.lr_scheduler`, `actor.min_lr_ratio` |
| Seq KL gate | 0.01 | `actor.flash_kl_threshold` |
| Dynamic filtering range | (0, 1) | `algo.dynamic_filtering_range` |
| vLLM max context / max generated tokens | 131072 / 32768 | `data.max_len` / `rollout.max_new_tokens` |
| Training context cap | 65536 | `data.train_max_len` |
| Sampling | temperature 1.0, top-p 1.0 | `rollout.temperature`, `rollout.top_p` |
| Async step (batch ahead training) | 2 | `train.async_queue_size` |
| Epochs | 10 (about 60 steps) | `train.num_episodes` |
| Save steps | 10 steps, plus the last step | `ckpt.save_steps` |
| Resume | 0 | `ckpt.load_enable` |

## Run

Prepare the dataset. This builds one image per task with pi baked in, and loads each task's skill when the session starts:

```bash
export SAVE_ROOT="$PWD/outputs/web_design_pi_flashreinforce" MODEL_PATH=/path/to/Qwen3.8-27B
PYTHONPATH=. python3 examples/web_design_pi_flashreinforce/prepare.py \
  --image-dir data/sif --output "$SAVE_ROOT/train_tasks.jsonl" --build-missing
```

No Apptainer on the node? Swap `--image-dir data/sif` for `--runtime docker`; images stay in the local Docker store.

Launch training:

```bash
bash examples/web_design_pi_flashreinforce/train_rl.sh
```

- Watch training on the Board at port 6006. `python -m board outputs/` brings it back later.
- `prepare.py`: `--task` / `--max-tasks` pick a subset; `--memory-mb` (16384) caps tasks without `memory_mb`; `--skip-image-check` skips the image preflight.
- Override any setting through its variable in `train_rl.sh`, e.g. `GROUP_SIZE=8 LR=1e-6 bash examples/web_design_pi_flashreinforce/train_rl.sh`.
- After a hard kill: `apptainer instance list | grep polar-<run id>`, or `docker ps -a --filter label=polar.run=<run id>` (the id is printed as `[rollout] run <id>`).

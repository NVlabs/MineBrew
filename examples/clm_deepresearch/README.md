# CLM Deep Research

This example trains Qwen3.5-9B to research questions while it manages its own context.

- **Agent**: pi with [pi-clm](https://github.com/lolipopshock/pi-clm). Before each request pi-clm writes the
  conversation to a file. The model edits that file with its ordinary tools, and the next request carries what it left.
- **Tasks**: the three environments of [DR Tulu 2](https://huggingface.co/collections/allenai/dr-tulu-2), trained
  together. Each question comes with a fixed document collection, which is searched offline.
- **Reward**: an LLM judge reads the agent's last message. Web and finance questions score 1 or 0 against a reference
  answer, science questions a weighted share of their rubrics.

| Partition | Questions | Documents |
|---|---|---|
| web | 1,131 | 258,477 |
| finance | 100 | 3,939 |
| science | 100 | 13,501 |

## <img height="16" src="https://octicons-col.vercel.app/zap/76B900">&nbsp;Run

Set up the cluster once as in [Running on Slurm](../../docs/slurm.md). The recipe holds the values we trained with, on
four nodes of four GB200 GPUs (185 GB each): twelve GPUs train, three serve the policy and one serves the judge.

> **Fit it to your nodes first.** GB200 nodes are arm64, and MineBrew supports x86_64 only: we ran on an image of our
> own. The recipe has not been run on x86_64. Set `actor.num_nodes`, `actor.num_gpus_per_node` and `vllm.num_engines`
> for your GPUs, and `--nodes` and `--gres` below. Training took up to 120 GB of a GPU's memory: with less, lower
> `data.train_max_len` or raise `fsdp.cp_size`.

1. Download the questions and their documents, then build the search indexes. They take 12 GB and a few minutes.
   Run it on a compute node, inside the image:

   ```bash
   for name in web finance science; do
     hf download "allenai/dr-tulu2-$name" --repo-type dataset --exclude "index/*" --local-dir "data/dr-tulu2/$name"
   done
   python examples/clm_deepresearch/build_index.py data/dr-tulu2
   ```

2. Name the judge in `slurm.env`. The launcher serves it on the last GPU of the last node:

   ```bash
   export JUDGE_MODEL="Qwen/Qwen3.8-27B"
   export JUDGE_ARGS="--max-model-len 65536"
   ```

3. Train. For an evaluation, put `rollout` in place of `train` and add `--vllm.num_engines 15`:

   ```bash
   sbatch -A <account> -p <partition> -t <time> --nodes=4 --gres=gpu:4 \
     examples/skill2env/recipe/slurm/mbrew.sbatch train \
     --harness examples/clm_deepresearch/harness/pi_clm.toml \
     --data examples/clm_deepresearch/data/dr_tulu2.toml \
     --recipe examples/clm_deepresearch/recipe/slurm/reinforcek_qwen35_9b_16gb200.toml
   ```

- The run saves a checkpoint after each step. The next job goes on from it, and from the sessions that were open.
- To serve the judge elsewhere, leave `JUDGE_MODEL` out and export `JUDGE_URL=http://<host>:<port>/v1`. Any
  OpenAI-compatible server will do, with the model named `judge`. Then set `vllm.num_engines` to 4.

## <img height="16" src="https://octicons-col.vercel.app/file-directory/76B900">&nbsp;The files

| File | What it is |
|---|---|
| `harness/pi_clm.toml` | The agent: its context window, pi-clm's settings and pi's own |
| `data/dr_tulu2.toml` | The dataset, its partitions and the reward |
| `recipe/slurm/reinforcek_qwen35_9b_16gb200.toml` | [REINFORCE-K](../../docs/algorithms/reinforce_k_recipe.md) on four nodes |
| `pi_clm.py` | The harness plugin: the `pi` preset with pi-clm beside it |
| `tasks.py` | The dataset reader: the prompt, and what a sandbox sees |
| `rewards.py` | The judge's prompts and the score |
| `build_index.py` | Writes one SQLite file per partition, with a BM25 index of its documents |
| `sandbox/` | The task image, with the commands `search` and `browse` that read the index |

## <img height="16" src="https://octicons-col.vercel.app/light-bulb/76B900">&nbsp;Good to know

- **The context window decides whether the model edits.** The untrained model edited its context in no session with
  a window of 131,072 tokens, and in about half of them with 65,536, at about the same reward. That is why the harness
  file sets the smaller one. The metric `context_edits` counts the edits of a session.
- **One session gives several traces.** An edit rewrites the history, which starts a new trace. So does each
  turn on which pi-clm asks for an edit, which `split_rerendered` in the harness file keeps for training. pi-clm's
  notes at 50, 75 and 90% are off: with them a session had 44% more tokens to train, at about the same reward.
- **The sandbox shares its node's network**, to reach the model. The harness file points the agent's commands at a
  proxy that does not exist, which keeps `curl`, `git` and Python off the web. It is a guard rail, not a wall.
- **The answers stay outside.** A sandbox mounts the folder of the indexes, not the question files.

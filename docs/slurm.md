# Running on Slurm

The [launcher](../examples/skill2env/recipe/slurm/mbrew.sbatch) starts Ray across the allocated nodes
and runs `mbrew` on the first. Use the same three files as on a workstation.

You need enroot and Pyxis. Check that `srun --help | grep container-image` prints a line.
Test the launcher with a small job first. The `srun` flags may need adjusting for your cluster.

## Set up once

Work in your project folder. Jobs are sent from it, and it must be on a filesystem every node sees.

1. Use a MineBrew image in a registry the cluster can reach. To build it from a checkout, run
   `docker build -f dockerfile/Dockerfile -t minebrew:cu13 .` and push it to your registry.
   Import it on a compute node.

   ```bash
   mkdir -p images
   srun -A <account> -p <partition> -t 120 \
     enroot import -o images/minebrew.sqsh docker://<registry>#<image>:<tag>
   ```

   For a private registry, enroot reads the login from `$ENROOT_CONFIG_PATH/.credentials` (by default
   `~/.config/enroot/.credentials`), a netrc file that you write.

2. Copy the launcher, its recipe and the file of cluster values from a MineBrew checkout:

   ```bash
   mkdir -p recipe && cp -r <checkout>/examples/skill2env/recipe/slurm recipe/
   cp recipe/slurm/slurm.env.example slurm.env
   ```

   The recipe names the model too, Qwen3.8-27B as shipped. For another one, change the model keys in
   `recipe/slurm/reinforcek_qwen38_27b.toml`: `model_name_or_path` under `[actor]`, the `[vllm]` and `[vllm.args]` tables,
   and `attn_implementation` under `[fsdp]`. `recipe/slurm/reinforcek_qwen4_35a3b_128h200.toml` is the job for
   Qwen4-35B-A3B on 16 nodes, whose keys differ throughout, and `recipe/slurm/reinforcek_muse_glimmer_32h200.toml`
   the one for Muse Glimmer 1.5 on 4 nodes.

3. Set the values in `slurm.env`. It is a shell file, and what it exports reaches every node.

   | Value | What it is |
   |---|---|
   | `IMAGE` | The `.sqsh` file from step 1 |
   | `MOUNTS` | Every filesystem the run reads or writes, at the same path inside the container: project folder, dataset, task images, model cache |
   | `HF_HOME` | Where models are downloaded to and loaded from, on a filesystem every node sees |
   | `HF_HUB_OFFLINE=1` | Optional, once the model is in `HF_HOME`: no process asks the hub, which turns some away when all ask at once |
   | `HF_TOKEN` | Optional, to download a gated model |
   | `JUDGE_MODEL`, `JUDGE_ARGS` | Optional, for a [reward that asks a judge](#a-reward-that-asks-a-judge) |
   | `TRITON_CACHE_DIR` and the lines beside it | Where compiled and tuned kernels are kept, so that the next job does not make them again |

   For a model named by its Hugging Face id, download it into `HF_HOME` before the first job, then set
   `HF_HUB_OFFLINE=1`. A first job that downloads it has all its engines ask the hub at once, and then all its
   training processes. The first line reads `slurm.env` as the launcher does, with the project folder as `REPO`:

   ```bash
   REPO=$PWD; source slurm.env
   srun -A <account> -p <partition> -t 60 --container-image="$IMAGE" --container-mounts="$MOUNTS" \
     --no-container-mount-home hf download <model id>
   ```

4. In the harness file, run the tasks under Apptainer and keep their images in a folder every node sees. A job
   builds task images with buildah, which works with this backend only.

   ```toml
   [runtime]
   backend = "apptainer"
   image_dir = "data/sif"
   ```

## Check before you queue

`mbrew doctor` with the three files reads the config and the tasks, and starts nothing. Without them it checks the
node alone. Run it inside the image on one node, with the values of `slurm.env`. `--nodes` is the node count of
the job you will send: the doctor takes every node to hold what this one does, and derives the run's split of
nodes and engines from that count as the job will.

```bash
REPO=$PWD; source slurm.env
srun -A <account> -p <partition> -t 10 --gres=gpu:8 --container-image="$IMAGE" --container-mounts="$MOUNTS" \
  --container-workdir="$PWD" --no-container-mount-home \
  mbrew doctor --harness harness/harness.toml --data data/data.toml \
  --recipe recipe/slurm/reinforcek_qwen38_27b.toml --nodes 32
```

- It ends with `Ready to brew.` or a count of things to fix.
- `run gpus` reads `256 of 256 on 32 nodes like this one: 128 to serve the policy, 128 to train it` with this
  recipe. It fails when a recipe writes counts for more GPUs than that many nodes hold. Without `--nodes` the
  doctor takes the node count of the Slurm job the check runs in, here one. It then sizes the run for one node,
  and `config` fails on the recipe's `fsdp.cp_size`: add the flag.
- `model` says whether a model named by its Hugging Face id is in the cache under `HF_HOME`. With
  `HF_HUB_OFFLINE=1` the line fails for a model that is not there, because the job would download nothing.
- `tasks` counts the task images the first job has to build.
- `sandboxes` counts the sessions that run at once and one node's share of them, with this recipe
  `about 64 on a node that runs a gateway (32 of 32 nodes)`. It warns when that many sandboxes, each at
  `runtime.memory_mb`, come to more than the node's memory. The share is the even one: a gateway whose tasks run
  long holds more.
- Warnings on `docker` and `task memory limits` are expected: no Docker daemon runs on a node, and a job cannot
  cap a task's memory.
- If `task images` reports `no buildah on PATH`, use an image with buildah before submitting the job.
- An `apptainer` warning (`cannot start a sandbox here`), repeated as `runtime.backend`, means the container
  lacks `CAP_SYS_ADMIN`, which stops Apptainer in a Docker container without `--privileged`. A job cannot change
  it, and whether sandboxes start on such a node has not been tried: the first job shows it.
- For another node count, put the key of [Another node count](#another-node-count) after the three files here
  too, and change `--nodes` with it.

## Send a job

```bash
sbatch -A <account> -p <partition> -t 2-00:00:00 recipe/slurm/mbrew.sbatch train \
  --harness harness/harness.toml --data data/data.toml --recipe recipe/slurm/reinforcek_qwen38_27b.toml
```

- The script asks for 32 nodes of 8 GPUs, which its recipe fills. For fewer, see
  [Another node count](#another-node-count).
- Everything after the script name is the `mbrew` command line. `rollout` in place of `train` runs the tasks and
  trains nothing.
- For the first job, add
  `--data.max_samples 32 --rollout.batch_size 8 --train.max_steps 1 --algo.dynamic_filtering_enable false --out outputs/launcher-test`:
  32 task images to build and one small step, in a folder of its own. Without `--out` the test saves into the
  run folder, and the real job would go on from its checkpoint. With filtering off the step is trained whatever
  the sessions score. Delete `outputs/launcher-test` afterwards: it holds a checkpoint a run can resume from,
  about six times the size of the model's weights, and an export of the model.
- Account, partition, QOS and time limit go on the `sbatch` line, or in `SBATCH_ACCOUNT`, `SBATCH_PARTITION`,
  `SBATCH_QOS` and `SBATCH_TIMELIMIT`.
- The job gets nothing from your shell's environment. A variable it needs goes in `slurm.env`, exported.
- The first job builds the task images before a model loads: on the first node, one for every four of its CPU
  cores and 32 at most (`runtime.build_workers`), into `runtime.image_dir`. The node needs internet access for
  it. Later jobs reuse them.
- The log is `slurm-<job id>.out` in the project folder. Its `[board]` line has the Board's address and port: the
  first node, port 6006 unless that is taken. From your own machine, reach it through the login node:
  `ssh -L 6006:<address>:<port> <login host>`, then open `http://localhost:6006`.
- If the project folder is a MineBrew checkout, its `minebrew/` runs in place of the image's copy.

## What a job changes

A job's container has no privileges: no Docker daemon runs there, it cannot cap a task's memory, and the only
network it can create for a task is an empty one. `recipe/slurm/reinforcek_qwen38_27b.toml` sets `runtime.network` and
`rollout.session_dir` for that, and a recipe of your own needs the same. Its `[runtime]` table is laid over the harness file's, key by key.

| Key | Value | Why |
|---|---|---|
| `runtime.image_builder` | `"buildah"` | Builds task images without a Docker daemon. Not written in the shipped recipe: a run under the Apptainer backend takes it where no Docker daemon answers, which is every job |
| `runtime.registry_mirror` | `"mirror.gcr.io"` | Optional, and not in the shipped recipe. buildah asks this Docker Hub mirror first: the hub allows one address 100 pulls in six hours, and a cluster often shares one |
| `runtime.network` | `"host"` | Tasks share their node's network, and so its ports. A network of a task's own, such as `ptp`, fails when its sandbox starts. A task that is to run without internet gets the empty one |
| `rollout.session_dir` | `"/tmp/minebrew/sessions"` | The working folder of each running session stays on its node. A shared filesystem such as Lustre cannot hold a sandbox's overlay |

- enroot mounts `/tmp` in memory by default, so these working folders count against the node's memory, and so
  does the scratch of the image builds on the first node. The folders are gone when the job ends, the ones kept
  with `--debug.keep_sessions` included. For a local disk, add it to `MOUNTS` and point `rollout.session_dir` at
  a folder on it. The session files (`ses_<session id>.json`) are saved in the run folder either way.
- The build scratch has no key. It goes where the job keeps its temporary files, so `export TMPDIR=<folder>` in
  `slurm.env` moves it to that disk. Ray's files move with it, and its socket paths must stay under 108
  characters: name a short path. Ray makes the folder on each node as it starts, before the builds. This has not
  been tried in a job.
- `runtime.memory_mb` has no effect in a job. In its place the launcher starts a watchdog on every node
  (`minebrew/runtime/memwatch.py`). Once a minute it writes the node's free memory and largest processes to
  `outputs/memwatch/<job id>/<node>.log`, or to `memwatch/` in the folder given with `--out`. It kills a task
  process above 128 GB, the largest one when the node is close to running out, and a sandbox that keeps forking.
  That session fails and the run goes on.

## A reward that asks a judge

With `JUDGE_MODEL` in `slurm.env`, the last GPU of the last node serves that model with vLLM, under the name `judge`.
`JUDGE_ARGS` holds further flags of `vllm serve`. Every worker finds its address in `JUDGE_URL`, which the data file
passes on to the rewards:

```toml
[rollout]
forward_env = ["JUDGE_URL"]
```

Every job sent from this folder then gives a GPU to a judge. Comment `JUDGE_MODEL` out before you send one whose
rewards ask none.

Set `vllm.num_engines` to one less than the GPUs of the serving nodes. The judge's log is
`outputs/judge/<job id>.log`. It loads while the policy does, so a reward has to ask again when nobody answers yet.
[`examples/clm_deepresearch/rewards.py`](../examples/clm_deepresearch/rewards.py) is one that does.

## Another node count

The launcher asks for nodes of eight GPUs. For nodes of four, add `--gres=gpu:4` to `sbatch`.

The split follows from the job: half of its nodes train the policy, the other half serve it with one engine a
GPU, and an odd node serves. One key does not follow. The recipe writes `rollout.vllm_generate_batch_size = 128`,
one task group an engine on 32 nodes. For another count, pass `--nodes` to `sbatch` and that key after the
three files, again one group an engine. Four nodes:

```bash
sbatch -A <account> -p <partition> -t 2-00:00:00 --nodes 4 recipe/slurm/mbrew.sbatch train \
  --harness harness/harness.toml --data data/data.toml --recipe recipe/slurm/reinforcek_qwen38_27b.toml \
  --rollout.vllm_generate_batch_size 16
```

| Key | 32 nodes | 4 nodes | Where it comes from |
|---|---|---|---|
| `actor.num_nodes` | 16 | 2 | Derived: half the nodes |
| `vllm.num_engines` | 128 | 16 | Derived: the other half's GPUs, one engine each |
| `rollout.vllm_generate_batch_size` | 128 | 16 | Written: task groups running at once. One per engine puts 16 sessions on each. At 32 an engine, the value a recipe without the key gets, the KV cache filled on the cluster this recipe ran on and half the sessions timed out |
| `rollout.gateway_count` | 128 | 16 | Derived: gateways of 32 places, for twice the sessions running at once. Ray spreads them over the nodes |
| `rollout.batch_size` | 64 | 64 | Written: task groups per training step. Times `rollout.n_samples_per_task`, it must divide evenly over the data-parallel groups: the training GPUs over `fsdp.cp_size`, one group a node here |

- `mbrew doctor` with `--nodes 4` and the same key says what the job resolves to. Its `run gpus` line reads
  `32 of 32 on 4 nodes like this one: 16 to serve the policy, 16 to train it`, and `sandboxes` reads
  `256 at once (16 task groups of 16)`.
- Without the key, a job of 4 nodes starts the recipe's 128 task groups on 16 engines: 128 sessions an engine,
  where 32 already filled the KV cache.
- Nodes with another GPU count also need `--gres` for `sbatch`, and that count in `fsdp.cp_size`, which the
  recipe writes as 8. The training GPUs of a node follow from the node.
- A value written after the three files wins over a derived one, as in any run: `--actor.num_nodes 1` on 4
  nodes leaves three to serve.

## When a job stops

Send the same line again from the same folder, and the run goes on from its last checkpoint. The recipe sets what
that takes: `ckpt.save_steps = 1` saves a checkpoint after every step and `ckpt.load_enable` loads the last one.
A recipe of your own needs both.

- A job that is preempted or loses a node is queued again by Slurm, where the cluster requeues jobs (`--requeue`
  in the script). Its log goes on in the same file.
- A job that runs out of time is not. Where Slurm tells a job when it ends (version 23.02 and later), the
  launcher passes that time as `--train.stop_at`: with less than ten minutes plus one training step left, the run
  saves a checkpoint and stops, and the job ends as failed. On an older Slurm the job is cut off at its time
  limit. Sent again, it goes on from the checkpoint of the last finished step.
- The run folder must be the same one: `outputs/train/<data>-<harness>-<recipe>`, named after the three
  files, or the folder given with `--out`.
- The tasks that were out when the job stopped run again. The recipe's `ckpt.open_tasks = "reuse"` keeps the
  sessions they had finished, so only the missing ones run.

A job that fails at the start names the cause in its log:

| In the log | Cause |
|---|---|
| `No <folder>/slurm.env` | The job was not sent from the project folder, or `slurm.env` is missing there |
| `Ray has not gathered <n> nodes in 15 minutes` | The other nodes did not start the image, or cannot reach the first node on port 6379 |
| `This run needs <x> GPUs and the cluster has <y>` | The recipe writes `actor.num_nodes` or `vllm.num_engines` for more nodes than the job has |
| `runtime.registry_mirror is read by the buildah builder` | The harness file does not use the Apptainer backend (step 4) |

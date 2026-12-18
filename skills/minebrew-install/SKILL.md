---
name: minebrew-install
description: Installs MineBrew on a machine and proves a run can start there. Use when the user wants to install, set up or try MineBrew, asks whether their GPUs, driver, Docker or Slurm cluster can run it, or hits an environment problem before the first run (no GPU in the container, open-file limit, Apptainer, disk space, Docker socket).
compatibility: Linux x86_64 with NVIDIA GPUs, A100 or newer (two or more to train, one to evaluate). Docker on a workstation, enroot with Pyxis on Slurm.
---

# Install MineBrew

MineBrew runs inside one Docker image that holds the whole stack (PyTorch, vLLM, Ray, the `mbrew` command). The
install is done when `mbrew doctor`, run inside that image, ends with `Ready to brew.`

Show the user each command before you run it. Ask first for anything that needs `sudo`, removes a container or
decides where large files go.

## 1. Look at the machine

From the MineBrew checkout (if there is none: `git clone https://github.com/NVlabs/MineBrew && cd MineBrew`):

```bash
python3 minebrew/doctor.py --json
```

The file needs Python 3.9 or newer and no package, so it runs before anything is installed. Its output has
`facts` (what the machine has) and `checks`. Each check has a `level` (`ok`, `warn`, `fail`), a `detail` and a
`fix`. On a host with an older Python, or none, pick the route by hand (`docker info`, `command -v sbatch`).
Step 4 runs the checks inside the image, except two that only the host can answer: the free space of Docker's
folder (`df -h "$(docker info -f '{{.DockerRootDir}}')"`) and `docker gpu runtime`
(`docker info -f '{{json .Runtimes}}'` must list `nvidia`).

Take the first row that matches:

| Fact | Route |
|---|---|
| `system.arch` is not `x86_64` | Stop. The image is built for x86_64 only |
| `stack.minebrew` is set | You are inside the image already: run `mbrew doctor` and read step 4 |
| `system.slurm` is true and `gpus` is empty | A Slurm login node: step 5, which runs the check on a compute node. The `gpu` check fails here, and so does `docker gpu runtime` on a login node whose Docker has no NVIDIA runtime. Neither says anything about the compute nodes: install no driver and no Docker runtime here |
| `docker.daemon` is set | Workstation: steps 2 to 4 |
| `system.slurm` is true | Slurm: step 5 |
| None of these | Docker is missing, is not running, or this user may not use it (`docker info` says which). Each fix needs `sudo`: ask the user, then repeat this step |

The check counts the GPUs a run started from this shell would see. If `system.cuda_visible_devices` is set, the
shell hides the others, and the container of step 3 does not get its value: run the check again with
`env -u CUDA_VISIBLE_DEVICES` in front.

On a workstation, clear the failed checks before step 2:

| Failed check | What to do |
|---|---|
| `gpu`, no GPU listed | `lspci -d 10de:` lists the machine's NVIDIA devices. Nothing printed: stop, it has no NVIDIA GPU. Otherwise the driver is missing, and installing it needs `sudo`: ask the user |
| `gpu architecture` | Stop. The stack is built for A100 and newer (compute capability 8.0) |
| `docker gpu runtime` | Install the NVIDIA Container Toolkit, then `sudo nvidia-ctk runtime configure --runtime=docker` and `sudo systemctl restart docker`. All need `sudo`: ask the user |

A `gpu` warning means one GPU. That is enough to evaluate a model (`mbrew rollout`) and too few to train one:
training needs two or more, some to serve the model to the agents while the others train it. Tell the user, and
go on only if evaluating is what they want.

Tell the user what the disks must hold:

- The image is about 46 GB. It goes to Docker's own folder, which the checks list as `disk /var/lib/docker` (or
  wherever Docker keeps its data). With less than 60 GB free there, stop and ask the user to make room.
- A task image is about half a GB, and a few take several. Docker builds each one in that same folder and keeps
  the build cache there. Under Apptainer the image then becomes a file in the folder the harness file names
  (`runtime.image_dir`), and Docker's copy is removed.
- Runs go to `outputs/` in the project folder. A checkpoint that a run can resume from is about six times the
  size of the model's weights (102 GB for a 9B model of 18 GB). The shipped recipes keep the last two, and up to
  ten exported copies of the model beside them.

## 2. Get the image

If `docker image ls minebrew:cu13` lists an image, compare its date with the last commit that changed what the
image holds:

```bash
docker image inspect -f '{{.Created}}' minebrew:cu13
git log -1 --format=%cI -- minebrew dockerfile pyproject.toml requirements.txt
```

An image newer than the commit is current: go to step 3. An older one runs an older MineBrew: replace it as
below.

Ask whether their team has published a MineBrew image. If so, pull it and name it `minebrew:cu13`:

```bash
docker pull <registry>/<image>:<tag>
docker tag <registry>/<image>:<tag> minebrew:cu13
```

If not, or if their image is older than the commit too, build it from the checkout:

```bash
docker build -f dockerfile/Dockerfile -t minebrew:cu13 .
```

- The build compiles GPU libraries from source and takes a long time. Run it in the background and tell the user.
- It needs the network and no GPU.
- The image holds its own copy of MineBrew, so after a `git pull` it is older than the checkout. Build again then
  (the compiled layers come from Docker's cache) and do step 3 again: a container keeps the image it was started
  from.

## 3. Start the container

A container named `minebrew` may exist already. Compare the image it runs with the image of step 2:

```bash
docker container inspect -f '{{.Image}}' minebrew
docker image inspect -f '{{.Id}}' minebrew:cu13
```

- `No such container`: go on below.
- The same ID twice: keep the container. `docker start minebrew` (it leaves a running one alone), then step 4.
- Two IDs, or step 4 has failed on this container: ask before `docker rm -f minebrew`, which ends whatever runs
  in the container. Then go on below.

See that port 6006 is free. This prints nothing if it is, and the `-p` row below says what to change if not:

```bash
ss -ltn | grep -w 6006
```

Ask the user:

- Which folder will hold their project. The checkout works for a first try. Run the command below from that
  folder.
- Where their datasets and model checkpoints are, and whether models come from the Hugging Face Hub. Each becomes
  a mount.
- On a shared machine, which GPUs the run may use.

```bash
docker run -d --name minebrew --gpus all --privileged --ipc host --ulimit nofile=65536:65536 \
  -p 127.0.0.1:6006:6006 -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:$PWD" -w "$PWD" minebrew:cu13
```

| Flag | Why |
|---|---|
| `--gpus all` | The container sees every GPU |
| `-v "$PWD:$PWD" -w "$PWD"` | The project folder, at the same path inside as outside. Under the Docker backend the host's Docker starts each task sandbox beside this container and mounts the session's working folder by its path |
| `-v /var/run/docker.sock:...` | The image holds the Docker client only. Task images are built by the host's Docker |
| `--privileged` | Apptainer needs it to start a sandbox and to cap its memory. Without the flag, set `runtime.backend = "docker"` in the harness file |
| `--ipc host` | Ray and PyTorch pass data through shared memory, and a container's own is 64 MB |
| `--ulimit nofile=65536:65536` | A run holds a socket and several pipes per session |
| `-p 127.0.0.1:6006:6006` | Keep the Board on localhost. Anyone who can reach it can read sessions and delete runs. If the host port is taken, use `-p 127.0.0.1:6012:6006` |

- `--privileged` and the Docker socket give the container root's reach over the host. Say so when you show the
  command.
- Add `-v /path:/path` for every other folder the run reads or writes, at the same path: datasets, local model
  folders, the targets of symlinks in the project.
- For models from the Hugging Face Hub, add `-v "$HOME/.cache/huggingface:/root/.cache/huggingface"` (the one
  mount whose path differs inside). Without it, downloads are lost with the container. A gated model also needs
  `-e HF_TOKEN`, with `HF_TOKEN` set in the shell that runs the command.
- To keep runs to some GPUs, add `-e CUDA_VISIBLE_DEVICES=0,1,2,3` with the numbers the user gave. A run then
  takes only those, and `mbrew doctor` counts only those. Do not use `--gpus` for this: a `--privileged`
  container holds the device of every GPU, whatever that flag names.
- The container runs as root, so what a run writes into the mounted folders belongs to root on the host.

## 4. Check it

```bash
docker exec -i -w "$PWD" minebrew mbrew doctor
```

From the host, a command reaches the container this way. `-w "$PWD"` runs it in the folder you are in, which
must be mounted at the same path (step 3 mounts the project folder). `-i` passes a script on stdin to the
command.

It prints one line per check (`✓` ok, `!` warning, `✗` failed) with the fix under it, and ends with
`Ready to brew.` or a count of things to fix. Where a fix changes a `docker run` flag, remove the container
(`docker rm -f minebrew`) and repeat step 3 with the new flags. Repeat until the last line is `Ready to brew.`

| Check | What it means | Fix |
|---|---|---|
| An error with `chdir to cwd` in place of the checks | The folder you are in is not mounted in the container | Run it from the project folder. If the error stays, the container was started without that folder: step 3 |
| `gpu`, no GPU listed | The container was started without GPUs, or `nvidia-smi` lists none of the numbers given with `-e CUDA_VISIBLE_DEVICES` | Start it again with `--gpus all`, and with numbers that `nvidia-smi` lists |
| `invalid choice: 'doctor'`, a failed `stack`, or no `mbrew` in the container | The image is older than the checkout, or is not a MineBrew image | Step 2, then step 3 |
| `open files` | The limit is below 65536 | Start it again with `--ulimit nofile=65536:65536` |
| `docker`, no daemon reachable | The Docker socket is not mounted, so Docker can build no task image and start no sandbox | Start it again with `-v /var/run/docker.sock:/var/run/docker.sock` |
| `apptainer`, `cannot start a sandbox here` | The container is not `--privileged` | Start it again with `--privileged`, or use the Docker backend |
| `task memory limits` | The container is `--privileged`, and the check found no memory control to hand to Apptainer's sandboxes | Run `stat -fc %T /sys/fs/cgroup` on the host. `tmpfs` means cgroup v1 (the older of Linux's two ways to limit a group of processes), which the check cannot read, so the warning says nothing there. `cgroup2fs` means the container did not get memory control when it started. In both cases tell the user and go on. Apptainer is still asked for each sandbox's cap (`runtime.memory_mb`), so a sandbox gets it or fails to start: if sessions then fail at their start, set `backend = "docker"` in the harness file |
| `driver` | The host's NVIDIA driver is older than 580, the first that runs the image's CUDA 13 | Run `docker exec -i -w "$PWD" minebrew python -c "import torch; print(torch.cuda.is_available())"`. `True`: go on. `False`: the image's fallback for older drivers, made for data-center GPUs, did not take, and the driver must be updated (`sudo`: ask the user) |
| `inotify instances` | Agents that watch files stop starting near 60 sessions | `sudo sysctl fs.inotify.max_user_instances=8192` on the host: ask the user |
| `disk .` | Less than 200 GB free where the project is | Put task images (`runtime.image_dir`) and runs (`--out`) on a larger disk and mount it. `mbrew doctor --path /big/disk` then lists its free space |

A warning does not change the last line. On a workstation, the `docker` and `apptainer` warnings each name a
flag of step 3 that is missing: start the container again with it, unless the user left it out on purpose.
Without it, `mbrew doctor` with the three files of a run fails a run that needs it (`task images` or `tasks`,
`runtime.backend`). A `driver` whose check in the table prints `False` has to be fixed too: a run would stop
when the model loads. For any other warning, tell the user what it says and go on.

## 5. On Slurm

The launcher, `examples/skill2env/recipe/slurm/mbrew.sbatch`, starts every node inside the image with
`srun --container-image`. That flag comes from Pyxis, a Slurm plugin that runs jobs in enroot containers. See
that the cluster has it:

```bash
srun --help | grep container-image
```

No output means no Pyxis: stop and tell the user that the launcher needs changes for their cluster. Test the launcher on a small allocation first.

Ask the user for:

- The account and partition to run under.
- A registry the cluster can reach. If needed, build the image as in step 2 and push it there.
- The filesystems every node sees, and where models are cached.

1. Choose the folder jobs will be sent from, on a filesystem every node sees. The checkout works for a first
   try. With a project folder of their own, copy `examples/skill2env/recipe/slurm/` into it as `recipe/slurm/`.
2. Import the image into that folder, on a compute node:

   ```bash
   mkdir -p images
   srun -A <account> -p <partition> -t 120 \
     enroot import -o images/minebrew.sqsh docker://<registry>#<image>:<tag>
   ```

   For a private registry, enroot reads the login from `$ENROOT_CONFIG_PATH/.credentials` (by default
   `~/.config/enroot/.credentials`), a netrc file: ask the user to write it.
3. Copy `examples/skill2env/recipe/slurm/slurm.env.example` to `slurm.env` in that folder. Its comments say what
   each value is. Set `MOUNTS` and `HF_HOME` from the user's answers; `IMAGE` names the file you imported
   already.
4. Run the check on a compute node, inside the image:

   ```bash
   REPO=$PWD; source slurm.env
   srun -A <account> -p <partition> -t 10 --gres=gpu:<GPUs of a node> --container-image="$IMAGE" \
     --container-mounts="$MOUNTS" --container-workdir="$PWD" --no-container-mount-home mbrew doctor
   ```

It must end with `Ready to brew.` The table of step 4 applies, with these differences:

- Warnings for `docker` and `task memory limits` are expected. No Docker daemon runs on a compute node (the
  Slurm recipe builds task images with buildah), and tasks in a job run without a memory cap.
- An `apptainer` warning (`cannot start a sandbox here`) has no flag to fix it in a job, and what Apptainer
  does on such a cluster has not been tried. Tell the user: the first job shows whether sandboxes start.
- If `task images` reports `no buildah on PATH`, use a MineBrew image with buildah to build the missing images.
- An `open files` failure is the node's hard limit (`ulimit -Hn`). A job cannot raise it: the user has to ask
  the cluster's admins.
- For a `driver` warning, run the check of the table through the `srun` line above, with
  `python -c "import torch; print(torch.cuda.is_available())"` in place of `mbrew doctor`. `False` means the
  nodes' driver must be updated, which is the admins' to do.

`docs/slurm.md` and the `minebrew-run` skill cover sending jobs.

## After the install

In the other skills and pages, `mbrew ...` and `python ...` are commands inside the image. On a workstation,
type them from the project folder with `docker exec -i -w "$PWD" minebrew` in front, as in step 4, or work in a
shell there: `docker exec -it -w "$PWD" minebrew bash`.

After a reboot, `docker start minebrew` brings the container back.

Offer the user two next steps:

- See a run first: `examples/skill2env/README.md` trains the shipped example.
- Set up their own agent, tasks and reward: the `minebrew-new-project` skill.

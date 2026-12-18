<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/title-dark.png">
    <img src="assets/title-light.png" alt="MineBrew: full-stack RL post-training for custom agents" width="566">
  </picture>
</div>

<br />

<div align="center">
  <a href="https://www.apache.org/licenses/LICENSE-2.0"><img src="https://img.shields.io/badge/License-Apache%202.0-green.svg" alt="Apache 2.0 License" /></a>
  <a href=""><img src="https://img.shields.io/badge/Website-coming_soon-8F7564.svg" alt="Website" /></a>
  <!-- <a href="https://www.alphaxiv.org/abs/2609.reinforcing-agents-collective-skills"><img src="https://img.shields.io/badge/📄_Paper-alphaXiv-red?style=flat-square" alt="Tech Report" /></a>
  <a href="https://hub.harborframework.com/datasets/skill2env"><img src="https://img.shields.io/badge/Dataset-HarborHub-orange" alt="Dataset" /></a> -->
  <!-- <a href="https://github.com/users/billxbf/packages/container/package/minebrew"><img src="https://img.shields.io/badge/Docker-cu13-2496ED.svg?logo=docker&logoColor=white" alt="Docker image" /></a> -->
</div>

<br />

- <img height="14" src="https://octicons-col.vercel.app/hubot/76B900"> **Your harness, your agent.** An agent isn't a loop. Design custom harnesses and how to reward constructed traces. MineBrew works with any agent.
- <img height="14" src="https://octicons-col.vercel.app/server/76B900"> **The infra is yours.** Deploy training, inference, rollout, sandboxing, and observability layers on your own hardware. No external service or API coupling.
- <img height="14" src="https://octicons-col.vercel.app/rocket/76B900"> **SOTA features made default.** Embedded fully async training, any-harness gateway, Token-in-Token-Out (TITO), Rollout Routing Replay (R3), sandbox pooling and more. 200+ configurable knobs with clever defaults. Reusable recipes and algorithms from battle-tested examples.

<br />

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/guide-dark.png">
    <img src="assets/guide-light.png" alt="How to brew an agent: bring a dataset, a policy model, a harness, a reward and a recipe" width="860">
  </picture>
</div>

<br />

## <img height="18" src="https://octicons-col.vercel.app/rocket/76B900">&nbsp;&nbsp;Getting started

Train Qwen3.5-9B on the 1,508 tasks of [Skill2Env-lite](https://github.com/NVlabs/Skill2Env) with the preset [pi agent](https://pi.dev/) on one workstation, for improved terminal use (e.g. [TB2.1](https://www.tbench.ai/news/terminal-bench-2-1)).

> **Requirements**
>
> - <img height="14" src="https://octicons-col.vercel.app/container/76B900"> Linux x86_64 with Docker, the NVIDIA Container Toolkit and [uv](https://docs.astral.sh/uv/).
> - <img height="14" src="https://octicons-col.vercel.app/cpu/76B900"> 8 NVIDIA GPUs (H100 or newer) for this example. Lower-end setups require custom configuration.
> - <img height="14" src="https://octicons-col.vercel.app/database/76B900"> About 50 GB for the MineBrew image, 270 GB for task images and 300 GB for checkpoints.

<details>
<summary><b><img height="14" src="https://octicons-col.vercel.app/download/76B900">&nbsp;&nbsp;Install with Docker</b></summary>

> ```bash
> git clone https://github.com/NVlabs/MineBrew && cd MineBrew
> ```
>
> ```bash
> docker pull ghcr.io/billxbf/minebrew:cu13
> ```
>
> ```bash
> docker run -d --name minebrew --gpus all --privileged --ipc host --ulimit nofile=65536:65536 \
>   -p 127.0.0.1:6006:6006 -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:$PWD" -w "$PWD" \
>   ghcr.io/billxbf/minebrew:cu13
> ```
>
> ```bash
> docker exec -i -w "$PWD" minebrew mbrew doctor                    # ends with: Ready to brew.
> ```
>
> Use a trusted host: the container runs with `--privileged` and the host Docker socket.

</details>

<details>
<summary><b><img height="14" src="https://octicons-col.vercel.app/database/76B900">&nbsp;&nbsp;Download the dataset</b></summary>

> Download the tasks on the host.
>
> ```bash
> uv tool install harbor && harbor download skill2env/skill2env-lite -o data
> ```

</details>

#### <img height="14" src="https://octicons-col.vercel.app/terminal/76B900">&nbsp;&nbsp;Brew with one command

> Open a shell in the container.
>
> ```bash
> docker exec -it -w "$PWD" minebrew bash
> ```
>
> Start training with three files.
>
> ```bash
> mbrew train \
>   --harness examples/skill2env/harness/pi.toml \
>   --data    examples/skill2env/data/harbor_s2elite.toml \
>   --recipe  examples/skill2env/recipe/workstation/reinforcek_qwen35_9b.toml
> ```
>
> To evaluate only, switch `train` to `rollout`.

#### <img height="14" src="https://octicons-col.vercel.app/graph/76B900">&nbsp;&nbsp;Watch it live on MineBoard

> Watch MineBoard at [127.0.0.1:6006](http://127.0.0.1:6006) after launching training.
>
> <p align="center"><img src="assets/board.gif" alt="A Qwen3.5-9B run on Skill2Env-lite, replayed fast on MineBoard" width="820"></p>
>


<br />

## <img height="18" src="https://octicons-col.vercel.app/book/76B900">&nbsp;&nbsp;Documentation

- [Installation and quick start](docs/quickstart.md)
- [Core concepts](docs/concepts.md)
- [Config reference](docs/config.md)
- [CLI reference](docs/cli.md)
- [Run on Slurm](docs/slurm.md)
- [Plugins](docs/plugins.md)
- [RL algorithms](docs/algorithms)

<br />

## <img height="18" src="https://octicons-col.vercel.app/heart/76B900">&nbsp;&nbsp;Acknowledgements

MineBrew coevolves with the following projects:
- [NeMo Molt](https://github.com/NVIDIA-NeMo/labs-molt) for RL training recipes.
- [NeMo Polar](https://github.com/NVIDIA-NeMo/ProRL-Agent-Server) for the any-harness rollout service.
- [NeMo Automodel](https://github.com/NVIDIA-NeMo/Automodel) for the PyTorch FSDP training backend.
- [vLLM](https://github.com/vllm-project/vllm) for efficient inference serving.
- [Ray](https://github.com/ray-project/ray) for scalable resource management.
- [Harbor](https://harborframework.com) for a modern agentic data hub.

<br />

## <img height="18" src="https://octicons-col.vercel.app/git-pull-request/76B900">&nbsp;&nbsp;Contributing

External contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
All commits must be signed off (`git commit -s`) per the
[Developer Certificate of Origin (DCO)](https://developercertificate.org/).

<br />

## <img height="18" src="https://octicons-col.vercel.app/law/76B900">&nbsp;&nbsp;License

[Apache License 2.0](LICENSE). Third-party attributions: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
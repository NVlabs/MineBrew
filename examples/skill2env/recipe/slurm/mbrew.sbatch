#!/bin/bash
# Submit from the project directory containing slurm.env. Pass cluster options before the script.
# sbatch -A <account> -p <partition> -t <time> recipe/slurm/mbrew.sbatch train --harness ... --data ... --recipe ...
# Use --ckpt.load_enable to resume requeued jobs from the last checkpoint.

#SBATCH --job-name=mbrew
#SBATCH --nodes=32              # override with sbatch --nodes=N
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:8
#SBATCH --exclusive
#SBATCH --requeue               # preempted, the job starts again by itself
#SBATCH --open-mode=append      # and keeps what it logged before
#SBATCH --export=NONE           # nothing of the submitting shell reaches the job or its agents
set -euo pipefail

REPO=$SLURM_SUBMIT_DIR
[ -f "$REPO/slurm.env" ] || { echo "No $REPO/slurm.env: copy slurm.env.example there and set your cluster's values" >&2; exit 1; }
source "$REPO/slurm.env"
: "${IMAGE:?slurm.env sets IMAGE, the MineBrew image as an enroot .sqsh file}"
: "${MOUNTS:?slurm.env sets MOUNTS, the filesystems the run reads and writes}"
HEAD_IP=$(getent hosts "$(hostname)" | awk '{print $1}')
CPUS=${SLURM_CPUS_PER_TASK:-$SLURM_CPUS_ON_NODE}   # every CPU of a node, unless --cpus-per-task asks for fewer
# Each node's memory, a line a minute: under outputs/memwatch, or in the run's folder when --out names it.
MEMLOG=$REPO/outputs/memwatch/$SLURM_JOB_ID
previous=
for word in "$@"; do
    [ "$previous" != --out ] || MEMLOG=$(realpath -m "$word")/memwatch
    [[ $word != --out=?* ]] || MEMLOG=$(realpath -m "${word#--out=}")/memwatch
    previous=$word
done
if [ -n "${JUDGE_MODEL:-}" ]; then   # the last node keeps its last GPU for a judge, which the rewards ask at JUDGE_URL
    JUDGE_NODE=$(scontrol show hostnames "$SLURM_JOB_NODELIST" | tail -n 1)
    JUDGE_URL=http://$(getent hosts "$JUDGE_NODE" | awk '{print $1}'):8100/v1/
    export JUDGE_MODEL JUDGE_ARGS JUDGE_NODE JUDGE_URL
fi
export REPO HEAD_IP MEMLOG SLURM_EXPORT_ENV=ALL

node() {  # worker | head <mbrew command line>
    set -euo pipefail
    # enroot presets these for torch jobs of one process a node; the trainer names its own ranks.
    unset MASTER_ADDR MASTER_PORT WORLD_SIZE RANK LOCAL_RANK
    # Ray's workers inherit what their node's Ray was started with. What is in the submit folder wins over the
    # image's copy (a MineBrew checkout, your plugins), and Ray's memory monitor is off as in a local run.
    export PYTHONPATH=$REPO RAY_memory_monitor_refresh_ms=0 RAY_USAGE_STATS_ENABLED=0
    cd "$REPO"
    # Tasks have no memory limit here. One that takes the node is ended before the kernel ends Ray.
    python -m minebrew.runtime.memwatch "$MEMLOG/$(hostname).log" &
    if [ -n "${JUDGE_MODEL:-}" ] && [ "${SLURMD_NODENAME:-$(hostname)}" = "$JUDGE_NODE" ]; then
        last=$(($(nvidia-smi --list-gpus | wc -l) - 1))
        mkdir -p "$REPO/outputs/judge"
        # shellcheck disable=SC2086  # JUDGE_ARGS is a list of flags
        CUDA_VISIBLE_DEVICES=$last vllm serve "$JUDGE_MODEL" --served-model-name judge --port 8100 ${JUDGE_ARGS:-} \
            > "$REPO/outputs/judge/$SLURM_JOB_ID.log" 2>&1 &
        CUDA_VISIBLE_DEVICES=$(seq -s , 0 $((last - 1)))   # what Ray finds on this node
        export CUDA_VISIBLE_DEVICES
    fi
    if [ "$1" = worker ]; then
        until (exec 3<> "/dev/tcp/$HEAD_IP/6379") 2> /dev/null; do sleep 2; done
        exec ray start --address="$HEAD_IP:6379" --block
    fi
    shift
    ray start --head --node-ip-address="$HEAD_IP" --port=6379
    export RAY_ADDRESS=$HEAD_IP:6379
    alive() { python -c "import ray; ray.init(logging_level='ERROR'); print(sum(node['Alive'] for node in ray.nodes()))"; }
    until [ "$(alive)" = "$SLURM_JOB_NUM_NODES" ]; do
        [ "$SECONDS" -lt 900 ] || { echo "Ray has not gathered $SLURM_JOB_NUM_NODES nodes in 15 minutes" >&2; exit 1; }
        sleep 5
    done
    # A run that knows when its job ends saves a checkpoint and stops before then. Slurm says when from 23.02 on.
    [ "$1" != train ] || [ -z "${SLURM_JOB_END_TIME:-}" ] || set -- "$@" --train.stop_at "$SLURM_JOB_END_TIME"
    mbrew "$@"
}

run() {
    srun --ntasks-per-node=1 --cpus-per-task="$CPUS" --container-image="$IMAGE" \
        --container-mounts="$MOUNTS" --no-container-mount-home "$@"
}
HEAD=${SLURMD_NODENAME:-$(hostname)}   # the name Slurm has for this node; hostname can print a longer one
if [ "$SLURM_JOB_NUM_NODES" -gt 1 ]; then
    run --nodes=$((SLURM_JOB_NUM_NODES - 1)) --exclude="$HEAD" bash -c "$(declare -f node); node worker" &
fi
# The job ends with the head, which ends the workers.
run --nodes=1 --nodelist="$HEAD" bash -c "$(declare -f node); node head \"\$@\"" _ "$@"

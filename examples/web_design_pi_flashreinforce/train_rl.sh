#!/usr/bin/env bash
# Async group FlashREINFORCE on the 50 skill2env web-design tasks with pi, each task's skill loaded: four vLLM engines
# and four FSDP GPUs. Sized for a small dataset: 8 prompts x 16 rollouts, 10 epochs (~60 steps), LR 2e-6. Eight prompts in
# flight keep 128 sessions.
# GROUP_SIZE rollouts per prompt share a Dr. GRPO group-mean baseline; all-pass / all-fail groups are
# dropped and backfilled with fresh prompts, so every step trains on PROMPT_BATCH_SIZE informative groups.
# Keep the 128k rollout context and 64k training cap with CP4 and CPU optimizer state.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${MOLT_PATH:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
: "${MODEL_PATH:?Set MODEL_PATH to the local policy model directory}"
SAVE_ROOT="${SAVE_ROOT:-$REPO_ROOT/outputs/web_design_pi_flashreinforce}"
PROMPT_DATASET="${PROMPT_DATASET:-$SAVE_ROOT/train_tasks.jsonl}"
CONTEXT_LENGTH="${CONTEXT_LENGTH:-131072}"
GROUP_SIZE="${GROUP_SIZE:-16}"

(( GROUP_SIZE >= 2 )) || { echo "GROUP_SIZE must be >= 2"; exit 1; }
test -d "$MODEL_PATH" || { echo "Policy model not found: $MODEL_PATH"; exit 1; }
test -s "$PROMPT_DATASET" || { echo "Prepared task dataset not found: $PROMPT_DATASET (run prepare.py)"; exit 1; }
RUNTIME=$(head -n1 "$PROMPT_DATASET" | grep -oE 'backend\W+\w+' | grep -oE '\w+$' || true)  # set by prepare.py --runtime
command -v "${RUNTIME:=apptainer}" >/dev/null || { echo "Task runtimes require $RUNTIME in PATH"; exit 1; }
mkdir -p "$SAVE_ROOT"
ulimit -n 65536 2>/dev/null || { echo "Training requires a nofile limit of at least 65536"; exit 1; }

export HF_HOME="${HF_HOME:-$HOME/.cache/huggingface}"
export TOKENIZERS_PARALLELISM=true
export RAY_USAGE_STATS_ENABLED=0
export VLLM_WORKER_MULTIPROC_METHOD=spawn
export NCCL_NVLS_ENABLE="${NCCL_NVLS_ENABLE:-0}"
export VLLM_ALLREDUCE_USE_SYMM_MEM="${VLLM_ALLREDUCE_USE_SYMM_MEM:-0}"
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
# Task containers have their own memory limits; the Ray monitor cannot reclaim their memory.
export RAY_memory_monitor_refresh_ms=0
export MOLT_DEFER_GRAD_SYNC="${MOLT_DEFER_GRAD_SYNC:-0}"

if ! ray status >/dev/null 2>&1; then
  ray start --head --num-gpus="${RAY_GPUS:-8}" --disable-usage-stats >/dev/null
  STARTED_RAY=1
else
  STARTED_RAY=0
fi
trap '[ "$STARTED_RAY" = "1" ] && ray stop --force >/dev/null 2>&1 || true' EXIT

RESUME_ARGS=()
[ "${RESUME:-0}" = "1" ] && RESUME_ARGS=(--ckpt.load_enable)
PREFIX_CACHE_ARGS=()
[ "${VLLM_PREFIX_CACHING:-1}" = "1" ] && PREFIX_CACHE_ARGS=(--vllm.enable_prefix_caching)
# Partial rollout lets weight refits interrupt generation. The loss uses each token's stored
# sampling probability even when one session spans several weight updates.
PARTIAL_ROLLOUT_ARGS=()
[ "${PARTIAL_ROLLOUT:-1}" = "1" ] && PARTIAL_ROLLOUT_ARGS=(--train.partial_rollout_enable)
# One sample per microbatch bounds padded training memory; token-budget bins can pad
# beyond their summed-length budget. Dynamic batching remains opt-in.
DYNAMIC_BATCH_ARGS=()
[ "${DYNAMIC_BATCH:-0}" = "1" ] && DYNAMIC_BATCH_ARGS=(--train.dynamic_batch_enable --train.max_tokens_per_gpu "${MAX_TOKENS_PER_GPU:-16384}")

cd "$REPO_ROOT"
python3 -u -m molt.cli.train_rl_ray \
  --actor.model_name_or_path "$MODEL_PATH" \
  --data.prompt_dataset "$PROMPT_DATASET" \
  --data.input_key prompt \
  --data.max_samples "${MAX_SAMPLES:-100000}" \
  --data.max_len "$CONTEXT_LENGTH" \
  --data.train_max_len "${TRAIN_MAX_LEN:-65536}" \
  --rollout.gateway_count "${GATEWAY_COUNT:-8}" \
  --rollout.gateway_concurrency "${GATEWAY_CONCURRENCY:-32}" \
  --rollout.session_timeout "${SESSION_TIMEOUT:-2700}" \
  --rollout.save_dir "$SAVE_ROOT/rollouts" \
  --rollout.batch_size "${PROMPT_BATCH_SIZE:-8}" \
  --rollout.vllm_generate_batch_size "${MAX_CONCURRENCY:-8}" \
  --rollout.n_samples_per_prompt "$GROUP_SIZE" \
  --rollout.temperature 1.0 \
  --rollout.top_p 1.0 \
  --rollout.max_new_tokens "${MAX_NEW_TOKENS:-32768}" \
  --train.micro_batch_size 1 \
  --train.num_episodes "${NUM_EPISODES:-10}" \
  --train.async_queue_size "${ASYNC_QUEUE_SIZE:-2}" \
  --train.steps_per_rollout 1 \
  --actor.num_nodes 1 \
  --actor.num_gpus_per_node "${ACTOR_GPUS:-4}" \
  --actor.freeze_visual_encoder \
  --actor.gradient_checkpoint full \
  --actor.adam.lr "${LR:-2e-6}" \
  --actor.lr_warmup_ratio "${LR_WARMUP_RATIO:-0.03}" \
  --actor.lr_scheduler cosine_with_min_lr \
  --actor.min_lr_ratio 0.25 \
  --actor.max_norm 1.0 \
  --algo.advantage.estimator dr_grpo \
  --algo.dynamic_filtering_enable \
  --algo.dynamic_filtering_range 0 1 \
  --actor.loss_mode flashreinforce \
  --actor.flash_kl_threshold "${FLASH_KL_THRESHOLD:-0.01}" \
  --algo.advantage.is_correction_level off \
  --algo.kl.init_coef 0 \
  --vllm.num_engines "${VLLM_NUM_ENGINES:-4}" \
  --vllm.tensor_parallel_size "${VLLM_TP_SIZE:-1}" \
  --vllm.tool_call_parser "${TOOL_CALL_PARSER:-qwen3_xml}" \
  --vllm.reasoning_parser "${REASONING_PARSER:-qwen3}" \
  --vllm.gpu_memory_utilization "${VLLM_GPU_MEMORY_UTILIZATION:-0.9}" \
  --vllm.max_num_batched_tokens "${VLLM_MAX_NUM_BATCHED_TOKENS:-16384}" \
  --vllm.mamba_ssm_cache_dtype float32 \
  --vllm.gdn_prefill_backend triton \
  --fsdp.param_dtype bf16 \
  --fsdp.attn_implementation "${FSDP_ATTN_IMPLEMENTATION:-sdpa}" \
  --fsdp.cp_size "${CP_SIZE:-4}" \
  --fsdp.offload "${FSDP_OFFLOAD:-optimizer}" \
  --ckpt.path "$SAVE_ROOT/state" \
  --ckpt.output_dir "$SAVE_ROOT/hf" \
  --ckpt.save_steps "${SAVE_STEPS:-10}" \
  --ckpt.save_hf \
  --ckpt.max_num "${MAX_CHECKPOINTS:-10}" \
  --ckpt.dcp_max_num 2 \
  --board.dir "$SAVE_ROOT" \
  "${RESUME_ARGS[@]}" "${PREFIX_CACHE_ARGS[@]}" "${PARTIAL_ROLLOUT_ARGS[@]}" "${DYNAMIC_BATCH_ARGS[@]}" \
  "$@"

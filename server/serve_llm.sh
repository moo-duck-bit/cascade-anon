#!/usr/bin/env bash
# Serve the backbone used in the paper (Qwen3-32B-FP8) with vLLM's OpenAI-compatible API.
# Paper setup: vLLM 0.8.5, transformers 4.51.3, one 48GB-class GPU, FP8 KV cache.
#
#   GPU=0 PORT=8100 server/serve_llm.sh
#
# CASCADE's default endpoint is http://127.0.0.1:8100/v1 with model name qwen3-32b (src/cascade/config.py).
set -euo pipefail

GPU=${GPU:-0}
PORT=${PORT:-8100}
MAXLEN=${MAXLEN:-32768}

exec env CUDA_VISIBLE_DEVICES="$GPU" vllm serve Qwen/Qwen3-32B-FP8 \
  --revision aa55da1ecc13d006e8b8e4f54579b1ea8c3db2df \
  --served-model-name qwen3-32b \
  --host 127.0.0.1 --port "$PORT" \
  --max-model-len "$MAXLEN" \
  --gpu-memory-utilization 0.95 \
  --enable-prefix-caching \
  --enable-chunked-prefill --max-num-batched-tokens 4096 \
  --kv-cache-dtype fp8 \
  --seed 0 \
  --generation-config vllm

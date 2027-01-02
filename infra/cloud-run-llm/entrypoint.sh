#!/usr/bin/env bash
# Start vLLM's OpenAI-compatible server on Cloud Run.
# MODEL_ID is a Hugging Face repo id, or an absolute directory such as
# /models/<subdir> when a Cloud Storage bucket is mounted at /models.
# Quantization is read from the checkpoint. Do not pass --quantization here:
# an in-flight bitsandbytes load of a 26B BF16 model does not fit in 32Gi RAM,
# and NVFP4 kernels do not run on the L4 (Ada).
set -euo pipefail

if [[ -z "${MODEL_ID+x}" ]]; then
	MODEL_ID="cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit"
fi
if [[ -z "${MAX_MODEL_LEN+x}" ]]; then
	MAX_MODEL_LEN="32768"
fi
if [[ -z "${PORT+x}" ]]; then
	PORT="8080"
fi

if [[ -z "${MODEL_ID}" ]]; then
	echo "MODEL_ID is empty" >&2
	exit 1
fi
if [[ "${MODEL_ID}" == -* || "${MODEL_ID}" == *"|"* || "${MODEL_ID}" == *$'\n'* || "${MODEL_ID}" == *$'\t'* || "${MODEL_ID}" == *" "* || "${MODEL_ID}" == *..* ]]; then
	echo "MODEL_ID contains an unsupported character" >&2
	exit 1
fi
if ! [[ "${MAX_MODEL_LEN}" =~ ^[1-9][0-9]*$ ]]; then
	echo "MAX_MODEL_LEN must be a positive integer" >&2
	exit 1
fi
if ! [[ "${PORT}" =~ ^[1-9][0-9]*$ ]]; then
	echo "PORT must be a positive integer" >&2
	exit 1
fi

args=(
	"${MODEL_ID}"
	--host 0.0.0.0
	--port "${PORT}"
	--served-model-name local
	--max-model-len "${MAX_MODEL_LEN}"
	--gpu-memory-utilization 0.90
	--kv-cache-dtype fp8
	--max-num-seqs 1
	--enforce-eager
	--safetensors-load-strategy prefetch
	--limit-mm-per-prompt '{"image":0,"audio":0}'
)

# Checkpoints published before the 2026-07-09 Gemma 4 canonical chat template
# omit the tool-call fixes. Set CHAT_TEMPLATE to a jinja path or a one-line
# template only for those checkpoints. Leave it unset when the repo ships one.
if [[ -n "${CHAT_TEMPLATE:-}" ]]; then
	if [[ "${CHAT_TEMPLATE}" == *"|"* || "${CHAT_TEMPLATE}" == *$'\n'* ]]; then
		echo "CHAT_TEMPLATE must be one line and must not contain '|'" >&2
		exit 1
	fi
	args+=(--chat-template "${CHAT_TEMPLATE}")
fi

exec vllm serve "${args[@]}"

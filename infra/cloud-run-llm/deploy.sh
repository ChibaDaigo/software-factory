#!/usr/bin/env bash
# Deploy an OpenAI-compatible vLLM service onto one NVIDIA L4.
# IAM auth, scale-to-zero, a single instance, and no GPU zonal redundancy are always set.
# Pass --gcs-bucket and --model-subdir to mount the bucket read-only at /models and
# set MODEL_ID=/models/<subdir>. Startup then reads weights from Cloud Storage.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -z "${SERVICE+x}" ]]; then
	SERVICE="software-factory-llm"
fi
if [[ -z "${MAX_MODEL_LEN+x}" ]]; then
	MAX_MODEL_LEN="32768"
fi

model_id_from_env=0
if [[ -n "${MODEL_ID+x}" ]]; then
	model_id_from_env=1
else
	MODEL_ID="cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit"
fi
model_id_from_flag=0

usage() {
	echo "usage: deploy.sh [--project ID] [--region REGION] [--model MODEL_ID] [--service NAME] [--max-model-len N] [--chat-template VALUE] [--gcs-bucket BUCKET] [--model-subdir DIR]" >&2
}

die() {
	echo "$1" >&2
	exit 1
}

require_value() {
	local flag="$1"
	if [[ $# -lt 2 || -z "${2:-}" ]]; then
		echo "${flag} requires a value" >&2
		exit 1
	fi
}

reject_delimiter() {
	local name="$1"
	local value="$2"
	if [[ "${value}" == *"|"* || "${value}" == *$'\n'* || "${value}" == *$'\t'* ]]; then
		echo "${name} must not contain '|' or a newline" >&2
		exit 1
	fi
}

reject_space() {
	local name="$1"
	local value="$2"
	if [[ "${value}" == *" "* ]]; then
		echo "${name} must not contain spaces" >&2
		exit 1
	fi
}

while [[ $# -gt 0 ]]; do
	case "$1" in
		--project)
			require_value "$1" "${2:-}"
			PROJECT_ID="$2"
			shift 2
			;;
		--region)
			require_value "$1" "${2:-}"
			REGION="$2"
			shift 2
			;;
		--model)
			require_value "$1" "${2:-}"
			MODEL_ID="$2"
			model_id_from_flag=1
			shift 2
			;;
		--service)
			require_value "$1" "${2:-}"
			SERVICE="$2"
			shift 2
			;;
		--max-model-len)
			require_value "$1" "${2:-}"
			MAX_MODEL_LEN="$2"
			shift 2
			;;
		--chat-template)
			require_value "$1" "${2:-}"
			CHAT_TEMPLATE="$2"
			shift 2
			;;
		--gcs-bucket)
			require_value "$1" "${2:-}"
			GCS_BUCKET="$2"
			shift 2
			;;
		--model-subdir)
			require_value "$1" "${2:-}"
			MODEL_SUBDIR="$2"
			shift 2
			;;
		-h | --help)
			usage
			exit 0
			;;
		*)
			echo "unknown argument: $1" >&2
			usage
			exit 1
			;;
	esac
done

if [[ -z "${PROJECT_ID:-}" || -z "${REGION:-}" ]]; then
	echo "PROJECT_ID and REGION are required (env or --project / --region)" >&2
	usage
	exit 1
fi
if [[ "${model_id_from_env}" -eq 1 && -z "${MODEL_ID}" ]]; then
	die "MODEL_ID must be non-empty"
fi
if [[ -z "${SERVICE}" ]]; then
	die "SERVICE must be non-empty"
fi

use_gcs=0
if [[ -n "${GCS_BUCKET:-}" || -n "${MODEL_SUBDIR:-}" ]]; then
	if [[ -z "${GCS_BUCKET:-}" || -z "${MODEL_SUBDIR:-}" ]]; then
		die "--gcs-bucket and --model-subdir must be set together"
	fi
	use_gcs=1
fi

if [[ "${use_gcs}" -eq 1 ]]; then
	if [[ "${model_id_from_env}" -eq 1 || "${model_id_from_flag}" -eq 1 ]]; then
		die "Unset MODEL_ID and omit --model when using --gcs-bucket. MODEL_ID is set to /models/<model-subdir>."
	fi
	if ! [[ "${GCS_BUCKET}" =~ ^[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]$ ]]; then
		die "--gcs-bucket must be a 3-63 character Cloud Storage bucket name"
	fi
	if [[ "${GCS_BUCKET}" == *..* || "${GCS_BUCKET}" == goog* || "${GCS_BUCKET}" == *google* || "${GCS_BUCKET}" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
		die "--gcs-bucket is not an allowed bucket name"
	fi
	if [[ "${#MODEL_SUBDIR}" -gt 200 ]] || [[ "${MODEL_SUBDIR}" == *..* ]] || ! [[ "${MODEL_SUBDIR}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*([/][A-Za-z0-9][A-Za-z0-9._-]*)*$ ]]; then
		die "--model-subdir must be a relative checkpoint directory"
	fi
	MODEL_ID="/models/${MODEL_SUBDIR}"
fi

if [[ -z "${MODEL_ID}" || -z "${SERVICE}" ]]; then
	die "MODEL_ID and SERVICE must be non-empty"
fi
reject_delimiter "MODEL_ID" "${MODEL_ID}"
reject_delimiter "SERVICE" "${SERVICE}"
reject_delimiter "PROJECT_ID" "${PROJECT_ID}"
reject_delimiter "REGION" "${REGION}"
reject_space "MODEL_ID" "${MODEL_ID}"
reject_space "SERVICE" "${SERVICE}"
reject_space "PROJECT_ID" "${PROJECT_ID}"
reject_space "REGION" "${REGION}"
if [[ "${MODEL_ID}" == -* || "${MODEL_ID}" == *..* ]]; then
	die "MODEL_ID contains an unsupported character"
fi
if ! [[ "${PROJECT_ID}" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]]; then
	die "PROJECT_ID must be a 6-30 character Cloud project id"
fi
if ! [[ "${SERVICE}" =~ ^[a-z]([a-z0-9-]{0,47}[a-z0-9])?$ ]]; then
	die "SERVICE must be a Cloud Run service name"
fi
if ! [[ "${MAX_MODEL_LEN}" =~ ^[1-9][0-9]{0,8}$ ]]; then
	die "MAX_MODEL_LEN must be a positive integer"
fi

case "${REGION}" in
	asia-southeast1 | asia-south1 | europe-west1 | europe-west4 | us-central1 | us-east4) ;;
	*)
		die "REGION ${REGION} has no Cloud Run L4. Use: asia-southeast1 asia-south1 europe-west1 europe-west4 us-central1 us-east4"
		;;
esac

if [[ -n "${CHAT_TEMPLATE:-}" ]]; then
	reject_delimiter "CHAT_TEMPLATE" "${CHAT_TEMPLATE}"
fi
if [[ -n "${HF_TOKEN:-}" ]]; then
	reject_delimiter "HF_TOKEN" "${HF_TOKEN}"
	reject_space "HF_TOKEN" "${HF_TOKEN}"
fi

ENV_VARS="^|^MODEL_ID=${MODEL_ID}|MAX_MODEL_LEN=${MAX_MODEL_LEN}"
if [[ -n "${CHAT_TEMPLATE:-}" ]]; then
	ENV_VARS="${ENV_VARS}|CHAT_TEMPLATE=${CHAT_TEMPLATE}"
fi
if [[ -n "${HF_TOKEN:-}" ]]; then
	ENV_VARS="${ENV_VARS}|HF_TOKEN=${HF_TOKEN}"
fi

# --no-gpu-zonal-redundancy avoids reserving multi-zone GPU capacity.
# Startup probe total is failureThreshold * periodSeconds, capped at 1800s on GPU.
cmd=(
	gcloud
	run
	deploy
	"${SERVICE}"
	"--project=${PROJECT_ID}"
	"--region=${REGION}"
	"--source=${SCRIPT_DIR}"
	--gpu=1
	--gpu-type=nvidia-l4
	--no-gpu-zonal-redundancy
	--min-instances=0
	--max-instances=1
	--no-allow-unauthenticated
	--cpu=8
	--memory=32Gi
	--no-cpu-throttling
	--port=8080
	--timeout=300
	--concurrency=1
	--execution-environment=gen2
	--startup-probe=initialDelaySeconds=0,timeoutSeconds=10,periodSeconds=10,failureThreshold=180,httpGet.path=/health,httpGet.port=8080
)

if [[ "${use_gcs}" -eq 1 ]]; then
	cmd+=(
		"--add-volume=name=models,type=cloud-storage,bucket=${GCS_BUCKET},readonly=true"
		--add-volume-mount=volume=models,mount-path=/models
	)
fi

cmd+=(
	"--set-env-vars=${ENV_VARS}"
	--quiet
)

if ! command -v gcloud >/dev/null 2>&1; then
	die "gcloud is required"
fi

"${cmd[@]}"

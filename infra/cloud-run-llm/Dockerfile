# Cloud Run NVIDIA L4 ships CUDA 13 (driver 580.x). vllm-openai:latest includes
# the Gemma 4 compressed-tensors MoE weight-mapping fixes missing in early gemma4-cu130.
# The default checkpoint is a 4-bit W4A16 AWQ of Gemma 4 26B-A4B-it (~16GB),
# which fits L4 24GB VRAM and the 32Gi instance memory. Swap models with MODEL_ID.
# deploy.sh can set MODEL_ID to /models/<subdir> when a Cloud Storage bucket is mounted there.
FROM vllm/vllm-openai:latest

COPY entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh

ENV MODEL_ID=cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit \
	MAX_MODEL_LEN=32768 \
	PORT=8080

EXPOSE 8080
ENTRYPOINT ["/entrypoint.sh"]

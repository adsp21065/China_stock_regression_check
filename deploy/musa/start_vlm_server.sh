#!/bin/bash
# Start Qwen2-VL-7B (llama-server, MUSA) on the MTT S80 for the VLM HTTP endpoint.
# Launched by systemd unit vlm-server.service; also usable by hand.
# Interface: http://0.0.0.0:8092/v1/chat/completions  (OpenAI-compatible, no auth, intranet only)
set -u
B=/home/ubuntu/llama.cpp-build/llama.cpp-master/build-musa/bin
GG=/home/ubuntu/.cache/huggingface/hub/models--lmstudio-community--Qwen2-VL-7B-Instruct-GGUF/blobs
MODEL=$GG/5e9d63f2419285a0d76c5da15f12a1e2f9f0f79096458a541d8c7f47efe5bc2e
MMPROJ=$GG/e315ed7aea5d835dd1dbee376b4f89478c240f56957901081d27e636a029e88b

# Wait for the S80 device node (driver loads asynchronously at boot).
for i in $(seq 1 60); do
    [ -e /dev/mtgpu.0 ] && break
    sleep 1
done

# `sg render -c` because a login shell started before usermod -aG render can carry
# stale supplementary groups (id shows no render group even though /etc/group has it).
exec sg render -c "$B/llama-server -m $MODEL --mmproj $MMPROJ -ngl 99 -t 8 -c 4096 --port 8092 --host 0.0.0.0 -dev MUSA0"
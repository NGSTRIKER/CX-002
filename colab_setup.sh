#!/usr/bin/env bash
set -euo pipefail

# Colab A100 80GB setup script for HOMIE + Qwen4-35B-A3B-Uncensored-Heretic-GGUF
pip install -q huggingface_hub

# Build llama.cpp with CUDA if llama-server is not already available
if ! command -v llama-server >/dev/null 2>&1; then
  git clone --depth 1 https://github.com/ggml-org/llama.cpp.git /content/llama.cpp
  cmake -B /content/llama.cpp/build /content/llama.cpp -DGGML_CUDA=ON
  cmake --build /content/llama.cpp/build --config Release -j"$(nproc)" --target llama-server
  export PATH="/content/llama.cpp/build/bin:$PATH"
fi

# Download Qwen4-35B-A3B-Uncensored-Heretic UD-Q4_K_XL (2-part split GGUF, ~36.24 GB)
mkdir -p ./models/qwen4-35b-a3b
hf download OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-GGUF \
  --include "Qwen4-35B-A3B-Uncensored-Heretic-UD-Q4_K_XL-*.gguf" \
  --local-dir ./models/qwen4-35b-a3b

echo "Starting llama-server on 127.0.0.1:8080..."
llama-server \
  -m ./models/qwen4-35b-a3b/Qwen4-35B-A3B-Uncensored-Heretic-UD-Q4_K_XL-00001-of-00002.gguf \
  -ngl 99 -fa on -c 32768 --jinja \
  --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0 \
  --host 127.0.0.1 --port 8080 > llama_server.log 2>&1 &

echo "Waiting for llama-server..."
until curl -s http://127.0.0.1:8080/health >/dev/null 2>&1; do
  sleep 2
done
echo "llama-server is ready! Run: python3 main.py --interactive"

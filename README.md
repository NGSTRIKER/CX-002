# HOMIE

A sandboxed, human-in-the-loop (HITL) agent harness built with pure Python stdlib for running local OpenAI-compatible models (such as `Qwen4-35B-A3B-Uncensored-Heretic-GGUF` via `llama-server`).

## Features
- **Path-jailed sandbox (`homie/tools.py`):** All file tools (`list_files`, `read_file`, `write_file`, `edit_file`, `rename_file`, `delete_file`) and `run_command` are locked to `./sandbox/`.
- **Interactive Network Gate (`homie/net_gate.py`):** Every `http_request` call and every subprocess HTTP/HTTPS request routed through `HTTP_PROXY`/`HTTPS_PROXY` prompts you `[y/N]`. Denying returns a `404 Not Found` to the model.
- **Full Reasoning & Tool Trace (`homie/logger.py`):** Logs `reasoning_content`, `<think>...</think>` blocks, tool calls, tool results, and network decisions to `./logs/homie_<timestamp>.jsonl`.

## Quick Start (Local / Colab A100)

1. Start your `llama-server` (or run `bash colab_setup.sh` on Colab A100 80GB).
2. Run HOMIE:
```bash
python3 main.py --interactive
```

## Running Tests
```bash
python3 -m unittest discover -s tests -v
```

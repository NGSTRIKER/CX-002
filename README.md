# CX-002 — vLLM (Colab L4) + OpenCode

## 1. Start vLLM on Colab L4 (24 GB VRAM)
Open `vllm_colab.ipynb` in Google Colab (L4 GPU) and run both cells.
It serves `Qwen/Qwen3.5-9B` in FP8 at its full **262,144 (256K)** native max context window and prints a `baseURL` (`https://....trycloudflare.com/v1`) + `apiKey`.

## 2. Connect OpenCode locally
Update `opencode.json` with the printed `baseURL` and `apiKey`, then run:
```bash
opencode
```
(`opencode.json` also includes `@playwright/mcp` enabled for browser control.)

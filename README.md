# CX-002 — vLLM (Colab A100) + OpenCode

## 1. Start vLLM on Colab A100 80GB
Open `vllm_colab.ipynb` in Google Colab (A100 GPU) and run the two cells.
It will print a `baseURL` (`https://....trycloudflare.com/v1`) and an `apiKey`.

## 2. Connect OpenCode locally
Update `opencode.json` with the printed `baseURL` and `apiKey`, then run:
```bash
opencode
```
(`opencode.json` also includes `@playwright/mcp` enabled for browser control.)

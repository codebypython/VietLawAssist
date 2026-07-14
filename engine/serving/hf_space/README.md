---
title: VietLawAssist 7B LoRA
emoji: 👀
colorFrom: gray
colorTo: indigo
sdk: gradio
sdk_version: 5.49.1
app_file: app.py
pinned: false
---

# VietLawAssist 7B LoRA Space

Gradio UI and OpenAI-compatible inference API powered by `llama.cpp` (`llama-server`), loading:
- Base model: `models/qwen2.5-7b-instruct-q4_k_m.gguf`
- LoRA adapter: `models/vietlaw_lora_7b.gguf`
- Source model repo: `kien1152005/7b-instruct-15k`

## Endpoints
- `GET /health`
- `POST /v1/chat/completions`

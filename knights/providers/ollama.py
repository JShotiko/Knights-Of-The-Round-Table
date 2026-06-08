from __future__ import annotations
from knights.providers.openai import OpenAIProvider


class OllamaProvider(OpenAIProvider):
    """Local Ollama daemon via its OpenAI-compatible endpoint at
    http://127.0.0.1:11434/v1.

    Ollama runs models on the host machine (Apple Silicon GPU acceleration on
    macOS), so:
      - No API key required — the registry passes the sentinel string `"ollama"`
        because the OpenAI SDK refuses an empty key, but Ollama ignores it.
      - No cost — every call is local CPU/GPU time, billed in fan noise, not
        dollars. Spend rollups will read $0 for ollama models unless you
        manually price them.
      - Vision works only for vision-capable local models (llava, llama3.2-
        vision, gemma3, etc.); pdf parsing isn't native — keep normalize mode
        for PDF uploads so they're rendered to images first.
    """
    family = "ollama"
    supports_native_pdf = False
    supports_native_images = False  # safer default; flip per-model if you know yours supports it

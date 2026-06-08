from __future__ import annotations
from knights.providers.openai import OpenAIProvider


class GroqProvider(OpenAIProvider):
    """Groq (fast inference for Llama / Kimi / DeepSeek / Qwen) via OpenAI-
    compatible endpoint at https://api.groq.com/openai/v1.

    Different company than xAI's Grok despite the similar name. Groq runs
    open-weight models on custom LPU hardware and offers a generous free tier.
    """
    family = "groq"
    # Most Groq-served models are text-only. Vision support varies by model
    # (Llama 3.2 vision, Llava, etc.); leaving images off as the safe default —
    # users who want vision can switch to Gemini / Claude / OpenAI.
    supports_native_pdf = False
    supports_native_images = False

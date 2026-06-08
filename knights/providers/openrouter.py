from __future__ import annotations
from knights.providers.openai import OpenAIProvider


class OpenRouterProvider(OpenAIProvider):
    """OpenRouter (proxy to dozens of model vendors, with per-model free tiers
    on some routes) via OpenAI-compatible endpoint at https://openrouter.ai/api/v1.

    Model names follow the `vendor/model` form, e.g. `deepseek/deepseek-chat`,
    `qwen/qwen3-30b-a3b:free`, `meta-llama/llama-3.3-70b-instruct:free`. The
    `:free` suffix routes through OpenRouter's free tier with rate limits.
    """
    family = "openrouter"
    # Image support depends on the upstream model OpenRouter is proxying.
    # Disabling here keeps the routing decisions explicit; vision via
    # OpenRouter is uncommon enough to not advertise by default.
    supports_native_pdf = False
    supports_native_images = False

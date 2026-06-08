from __future__ import annotations
from knights.providers.openai import OpenAIProvider


class GrokProvider(OpenAIProvider):
    """xAI Grok via OpenAI-compatible endpoint. Inherits OpenAIProvider's streaming;
    overrides class-level attributes (family, capability flags) for the registry."""
    family = "xai"
    supports_native_pdf = False  # xAI PDF support is inconsistent; safe default
    supports_native_images = True

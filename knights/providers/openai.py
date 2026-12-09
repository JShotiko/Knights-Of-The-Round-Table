from __future__ import annotations
import base64
import logging
from typing import Callable
from openai import AsyncOpenAI
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost

log = logging.getLogger(__name__)


class OpenAIProvider:
    family = "openai"
    supports_native_pdf = True
    supports_native_images = True

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        pricing: dict[str, ModelPrice],
        max_tokens: int = 16384,  # reasoning tokens count against this limit
    ) -> None:
        self._client = client
        self.name = model
        self._pricing = pricing
        self._max_tokens = max_tokens

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
        temperature: float | None = None,
    ) -> ProviderResult:
        content: list[dict] = []

        # Text chunks first (extracted PDF text in normalize mode + plain text uploads).
        if prepared.text_chunks:
            content.append({"type": "text", "text": "\n\n".join(prepared.text_chunks)})

        if prepared.mode == "native":
            for f in prepared.files:
                if f.mime.startswith("image/"):
                    b64 = base64.b64encode(f.data).decode()
                    content.append({
                        "type": "image_url",
                        "image_url": {"url": f"data:{f.mime};base64,{b64}"},
                    })
                elif f.mime == "application/pdf":
                    # Native PDF via Chat Completions requires Files API (Slice 6).
                    log.warning(
                        "%s does not support native PDF via Chat Completions; skipping %s",
                        "xAI Grok" if self.family == "xai" else "OpenAI",
                        f.original_name,
                    )
                # Other mime types (text/*) are already in text_chunks; nothing to do.
        else:
            # Normalize mode: every image (PDF page renders + uploaded images) as data URL.
            for img_bytes, img_mime in prepared.images:
                b64 = base64.b64encode(img_bytes).decode()
                content.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{img_mime};base64,{b64}"},
                })

        # User text last.
        content.append({"type": "text", "text": user_text})

        collected: list[str] = []
        usage_in = 0
        usage_out = 0

        create_kwargs: dict = {
            "model": self.name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            # GPT-5 / o1 / o3 / o4-mini reject `max_tokens` and require
            # `max_completion_tokens`. The latter works for legacy chat models
            # too, so we always use it. Same logic for xAI (Grok) which
            # subclasses this provider.
            "max_completion_tokens": self._max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            create_kwargs["temperature"] = temperature
        stream = await self._client.chat.completions.create(**create_kwargs)

        async for chunk in stream:
            if chunk.choices:
                delta = chunk.choices[0].delta
                if delta and getattr(delta, "content", None):
                    text = delta.content
                    collected.append(text)
                    on_token(text)
            if chunk.usage is not None:
                usage_in = chunk.usage.prompt_tokens
                usage_out = chunk.usage.completion_tokens

        text = "".join(collected)
        return ProviderResult(
            text=text,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )

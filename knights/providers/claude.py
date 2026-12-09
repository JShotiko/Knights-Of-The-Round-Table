from __future__ import annotations
import base64
from typing import Callable
from anthropic import AsyncAnthropic
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost


class ClaudeProvider:
    family = "anthropic"
    supports_native_pdf = True
    supports_native_images = True

    def __init__(
        self,
        client: AsyncAnthropic,
        model: str,
        pricing: dict[str, ModelPrice],
        max_tokens: int = 4096,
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

        # Native files: PDFs as document blocks, images as image blocks.
        if prepared.mode == "native":
            for f in prepared.files:
                if f.mime == "application/pdf":
                    content.append({
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.b64encode(f.data).decode(),
                        },
                    })
                elif f.mime.startswith("image/"):
                    content.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": f.mime,
                            "data": base64.b64encode(f.data).decode(),
                        },
                    })

        # Normalize mode: PDF page renders + uploaded images live in prepared.images.
        if prepared.mode != "native":
            for img_bytes, img_mime in prepared.images:
                content.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": img_mime,
                        "data": base64.b64encode(img_bytes).decode(),
                    },
                })

        # Text chunks (extracted PDF text, plain text/md uploads) — prepend as a single block.
        if prepared.text_chunks:
            joined = "\n\n".join(prepared.text_chunks)
            content.append({"type": "text", "text": joined})

        # The actual user question goes last.
        content.append({"type": "text", "text": user_text})

        collected: list[str] = []
        usage_in = 0
        usage_out = 0
        stream_kwargs: dict = {
            "model": self.name,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": self._max_tokens,
        }
        if temperature is not None:
            # Claude accepts 0-1; the council form allows up to 2 for other providers.
            stream_kwargs["temperature"] = min(temperature, 1.0)
        async with self._client.messages.stream(**stream_kwargs) as stream:
            async for event in stream:
                if (
                    getattr(event, "type", None) == "content_block_delta"
                    and getattr(event.delta, "type", None) == "text_delta"
                ):
                    text = event.delta.text
                    collected.append(text)
                    on_token(text)
            final = await stream.get_final_message()
            usage_in = final.usage.input_tokens
            usage_out = final.usage.output_tokens

        text = "".join(collected)
        return ProviderResult(
            text=text,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )

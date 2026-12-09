from __future__ import annotations
from typing import Callable
from google import genai
from google.genai import types as gtypes
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost


class GeminiProvider:
    family = "google"
    supports_native_pdf = True
    supports_native_images = True

    def __init__(
        self,
        client: genai.Client,
        model: str,
        pricing: dict[str, ModelPrice],
        max_tokens: int = 16384,  # thinking tokens count against this limit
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
        contents: list = []

        # Text first (extracted PDF text in normalize mode + plain text uploads).
        if prepared.text_chunks:
            contents.append("\n\n".join(prepared.text_chunks))

        # Files / images
        if prepared.mode == "native":
            for f in prepared.files:
                if f.mime.startswith("image/") or f.mime == "application/pdf":
                    contents.append(gtypes.Part.from_bytes(data=f.data, mime_type=f.mime))
                # other mime types (text/plain, text/markdown) already handled above
        else:
            for img_bytes, img_mime in prepared.images:
                contents.append(gtypes.Part.from_bytes(data=img_bytes, mime_type=img_mime))

        # User text last
        contents.append(user_text)

        collected: list[str] = []
        usage_in = 0
        usage_out = 0

        config: dict = {
            "system_instruction": system,
            "max_output_tokens": self._max_tokens,
        }
        if temperature is not None:
            config["temperature"] = temperature
        stream = await self._client.aio.models.generate_content_stream(
            model=self.name,
            contents=contents,
            config=config,
        )
        async for chunk in stream:
            text = getattr(chunk, "text", None)
            if text:
                collected.append(text)
                on_token(text)
            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                pin = getattr(usage, "prompt_token_count", None)
                pout = getattr(usage, "candidates_token_count", None)
                # Thinking tokens are billed as output but reported separately.
                pthink = getattr(usage, "thoughts_token_count", None)
                if pin is not None:
                    usage_in = pin
                if pout is not None:
                    usage_out = pout + (pthink if isinstance(pthink, int) else 0)

        text_full = "".join(collected)
        return ProviderResult(
            text=text_full,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )

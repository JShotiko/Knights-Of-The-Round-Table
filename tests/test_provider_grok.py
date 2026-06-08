import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.grok import GrokProvider
from knights.storage.pricing import ModelPrice


def _delta_chunk(text: str) -> MagicMock:
    chunk = MagicMock()
    delta = MagicMock(); delta.content = text
    choice = MagicMock(); choice.delta = delta
    chunk.choices = [choice]
    chunk.usage = None
    return chunk


def _final_chunk(in_tokens: int, out_tokens: int) -> MagicMock:
    chunk = MagicMock()
    chunk.choices = []
    usage = MagicMock(); usage.prompt_tokens = in_tokens; usage.completion_tokens = out_tokens
    chunk.usage = usage
    return chunk


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_grok_provider_streams_and_records_usage() -> None:
    chunks = [_delta_chunk("Yo"), _final_chunk(8, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"grok-4": ModelPrice(input_per_mtok=5.0, output_per_mtok=15.0)}
    provider = GrokProvider(client=fake_client, model="grok-4", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief", user_text="hi", prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Yo"
    assert result.tokens_in == 8
    assert result.tokens_out == 1
    assert result.cost_usd == pytest.approx(8 / 1_000_000 * 5.0 + 1 / 1_000_000 * 15.0)


def test_grok_class_attributes() -> None:
    """Grok subclasses OpenAIProvider but has its own family + capability flags."""
    assert GrokProvider.family == "xai"
    assert GrokProvider.supports_native_pdf is False
    assert GrokProvider.supports_native_images is True


@pytest.mark.asyncio
async def test_grok_native_pdf_logs_xai_specific_warning(caplog) -> None:
    import logging
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"grok-4": ModelPrice(input_per_mtok=5.0, output_per_mtok=15.0)}
    provider = GrokProvider(client=fake_client, model="grok-4", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="report.pdf", original_name="Q4-report.pdf",
        mime="application/pdf", data=b"%PDF-1.4 fake",
    ))

    with caplog.at_level(logging.WARNING):
        await provider.stream(
            system="s", user_text="summarize",
            prepared=prepared, on_token=lambda _: None,
        )

    # The warning specifically mentions xAI/Grok, NOT OpenAI
    msgs = [r.message for r in caplog.records]
    assert any("Grok" in m or "xAI" in m for m in msgs)
    assert not any("OpenAI" in m for m in msgs)
    # And mentions the user's filename
    assert any("Q4-report.pdf" in m for m in msgs)


@pytest.mark.asyncio
async def test_grok_native_image_works_via_inherited_path() -> None:
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"grok-4": ModelPrice(input_per_mtok=5.0, output_per_mtok=15.0)}
    provider = GrokProvider(client=fake_client, model="grok-4", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="img.png", original_name="img.png",
        mime="image/png", data=b"\x89PNG\r\n\x1a\nfake",
    ))

    await provider.stream(
        system="s", user_text="describe",
        prepared=prepared, on_token=lambda _: None,
    )
    user_content = fake_client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    image_blocks = [c for c in user_content if c.get("type") == "image_url"]
    assert len(image_blocks) == 1
    assert "image/png" in image_blocks[0]["image_url"]["url"]

import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.openai import OpenAIProvider
from knights.storage.pricing import ModelPrice


def _delta_chunk(text: str) -> MagicMock:
    """Mimic openai's ChatCompletionChunk shape."""
    chunk = MagicMock()
    delta = MagicMock()
    delta.content = text
    choice = MagicMock()
    choice.delta = delta
    chunk.choices = [choice]
    chunk.usage = None
    return chunk


def _final_chunk(in_tokens: int, out_tokens: int) -> MagicMock:
    chunk = MagicMock()
    chunk.choices = []
    usage = MagicMock()
    usage.prompt_tokens = in_tokens
    usage.completion_tokens = out_tokens
    chunk.usage = usage
    return chunk


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_openai_provider_streams_and_records_usage() -> None:
    chunks = [_delta_chunk("Hi"), _delta_chunk(" there"), _final_chunk(10, 3)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="say hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hi there"
    assert result.text == "Hi there"
    assert result.tokens_in == 10
    assert result.tokens_out == 3
    assert result.cost_usd == pytest.approx(10 / 1_000_000 * 2.5 + 3 / 1_000_000 * 10.0)
    fake_client.chat.completions.create.assert_called_once()
    kwargs = fake_client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5"
    assert kwargs["stream"] is True
    assert kwargs["stream_options"] == {"include_usage": True}
    msgs = kwargs["messages"]
    assert msgs[0]["role"] == "system"
    assert msgs[0]["content"] == "be brief"
    assert msgs[1]["role"] == "user"


@pytest.mark.asyncio
async def test_openai_native_image_attaches_data_url() -> None:
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="img.jpg", original_name="img.jpg",
        mime="image/jpeg", data=b"\xff\xd8\xff\xe0fake_jpeg",
    ))

    await provider.stream(
        system="s", user_text="describe",
        prepared=prepared, on_token=lambda _: None,
    )
    kwargs = fake_client.chat.completions.create.call_args.kwargs
    user_msg = kwargs["messages"][1]
    image_blocks = [c for c in user_msg["content"] if c.get("type") == "image_url"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
async def test_openai_native_pdf_logs_warning_and_skips(caplog) -> None:
    import logging
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="doc.pdf", original_name="My Document.pdf",
        mime="application/pdf", data=b"%PDF-1.4 fake",
    ))

    with caplog.at_level(logging.WARNING):
        await provider.stream(
            system="s", user_text="q",
            prepared=prepared, on_token=lambda _: None,
        )

    # Warning emitted with the original filename and "OpenAI" label
    assert any(
        "OpenAI" in r.message and "My Document.pdf" in r.message
        for r in caplog.records
    )
    # PDF was NOT attached as a content block
    user_content = fake_client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    pdf_or_doc = [c for c in user_content if c.get("type") in ("file", "document", "pdf")]
    assert pdf_or_doc == []


@pytest.mark.asyncio
async def test_openai_normalize_mode_uses_text_chunks_and_images() -> None:
    from knights.providers.base import PreparedInput

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)

    prepared = PreparedInput(mode="normalize")
    prepared.text_chunks.append("Extracted text")
    prepared.images.append((b"\x89PNG\r\n\x1a\nfake-page", "image/png"))

    await provider.stream(
        system="s", user_text="user question",
        prepared=prepared, on_token=lambda _: None,
    )
    user_content = fake_client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    text_blocks = [c for c in user_content if c.get("type") == "text"]
    image_blocks = [c for c in user_content if c.get("type") == "image_url"]
    assert any("Extracted text" in c["text"] for c in text_blocks)
    assert any(c["text"] == "user question" for c in text_blocks)
    assert len(image_blocks) == 1
    assert image_blocks[0]["image_url"]["url"].startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_openai_normalize_mode_preserves_image_mime() -> None:
    from knights.providers.base import PreparedInput

    chunks = [_delta_chunk("ok"), _final_chunk(1, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)

    prepared = PreparedInput(mode="normalize")
    prepared.images.append((b"\xff\xd8\xff\xe0fakejpg", "image/jpeg"))

    await provider.stream(
        system="s", user_text="describe",
        prepared=prepared, on_token=lambda _: None,
    )
    user_content = fake_client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
    image_blocks = [c for c in user_content if c.get("type") == "image_url"]
    assert any("data:image/jpeg;base64," in c["image_url"]["url"] for c in image_blocks)

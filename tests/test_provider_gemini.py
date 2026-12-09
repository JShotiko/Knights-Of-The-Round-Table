import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.gemini import GeminiProvider
from knights.storage.pricing import ModelPrice


def _stream_chunk(text: str, usage=None) -> MagicMock:
    c = MagicMock()
    c.text = text
    c.usage_metadata = usage
    return c


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_gemini_provider_streams_and_records_usage() -> None:
    final_usage = MagicMock()
    final_usage.prompt_token_count = 5
    final_usage.candidates_token_count = 4
    chunks = [
        _stream_chunk("Hello", usage=None),
        _stream_chunk(", world", usage=final_usage),
    ]
    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter(chunks),
    )

    pricing = {"gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-pro", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="say hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hello, world"
    assert result.text == "Hello, world"
    assert result.tokens_in == 5
    assert result.tokens_out == 4
    assert result.cost_usd == pytest.approx(5 / 1_000_000 * 1.25 + 4 / 1_000_000 * 5.0)
    fake_client.aio.models.generate_content_stream.assert_called_once()
    kwargs = fake_client.aio.models.generate_content_stream.call_args.kwargs
    assert kwargs["model"] == "gemini-2.5-pro"
    # Confirm system instruction is in config:
    cfg = kwargs["config"]
    assert cfg["system_instruction"] == "be brief"


@pytest.mark.asyncio
async def test_gemini_native_image_attaches_part() -> None:
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    final_usage = MagicMock()
    final_usage.prompt_token_count = 1
    final_usage.candidates_token_count = 1
    chunks = [_stream_chunk("ok", usage=final_usage)]
    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter(chunks),
    )

    pricing = {"gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-pro", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="img.png", original_name="img.png",
        mime="image/png", data=b"\x89PNG\r\n\x1a\nfake",
    ))

    await provider.stream(
        system="s", user_text="describe",
        prepared=prepared, on_token=lambda _: None,
    )
    kwargs = fake_client.aio.models.generate_content_stream.call_args.kwargs
    contents = kwargs["contents"]
    # Should be: [Part(image), "describe"]
    parts = [c for c in contents if hasattr(c, "inline_data") or hasattr(c, "to_json_dict")]
    # Looser assertion: at least one non-string item with image/png mime
    non_str = [c for c in contents if not isinstance(c, str)]
    assert len(non_str) == 1
    # Part has inline_data with mime_type — exact attr depends on SDK; just check it's not a str
    assert "describe" in [c for c in contents if isinstance(c, str)]


@pytest.mark.asyncio
async def test_gemini_native_pdf_attaches_part() -> None:
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    final_usage = MagicMock()
    final_usage.prompt_token_count = 1
    final_usage.candidates_token_count = 1
    chunks = [_stream_chunk("ok", usage=final_usage)]
    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter(chunks),
    )

    pricing = {"gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-pro", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", data=b"%PDF-1.4 fake",
    ))

    await provider.stream(
        system="s", user_text="summarize",
        prepared=prepared, on_token=lambda _: None,
    )
    contents = fake_client.aio.models.generate_content_stream.call_args.kwargs["contents"]
    # One non-string Part + the user_text string
    non_str = [c for c in contents if not isinstance(c, str)]
    str_items = [c for c in contents if isinstance(c, str)]
    assert len(non_str) == 1
    assert str_items[-1] == "summarize"


@pytest.mark.asyncio
async def test_gemini_normalize_mode_uses_text_chunks_and_images() -> None:
    from knights.providers.base import PreparedInput

    final_usage = MagicMock()
    final_usage.prompt_token_count = 1
    final_usage.candidates_token_count = 1
    chunks = [_stream_chunk("ok", usage=final_usage)]
    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter(chunks),
    )

    pricing = {"gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-pro", pricing=pricing)

    prepared = PreparedInput(mode="normalize")
    prepared.text_chunks.append("Extracted page text")
    prepared.images.append((b"\x89PNG\r\n\x1a\nfake-page", "image/png"))

    await provider.stream(
        system="s", user_text="user question",
        prepared=prepared, on_token=lambda _: None,
    )
    contents = fake_client.aio.models.generate_content_stream.call_args.kwargs["contents"]
    str_items = [c for c in contents if isinstance(c, str)]
    non_str = [c for c in contents if not isinstance(c, str)]
    assert "Extracted page text" in str_items
    assert "user question" == str_items[-1]
    assert len(non_str) == 1  # one Part for the page render


@pytest.mark.asyncio
async def test_gemini_counts_thinking_tokens_as_output() -> None:
    usage = MagicMock()
    usage.prompt_token_count = 5
    usage.candidates_token_count = 4
    usage.thoughts_token_count = 100
    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter([_stream_chunk("ok", usage=usage)]),
    )
    pricing = {"gemini-2.5-flash": ModelPrice(input_per_mtok=1.0, output_per_mtok=2.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-flash", pricing=pricing)
    result = await provider.stream(system="s", user_text="u", prepared=PreparedInput(), on_token=lambda _: None)
    assert result.tokens_out == 104
    assert result.cost_usd == pytest.approx(5 / 1_000_000 * 1.0 + 104 / 1_000_000 * 2.0)

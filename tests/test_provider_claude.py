import pytest
from unittest.mock import AsyncMock, MagicMock
from knights.providers.base import PreparedInput
from knights.providers.claude import ClaudeProvider
from knights.storage.pricing import ModelPrice


class _FakeStream:
    """Async context manager that yields fake stream events."""
    def __init__(self, events):
        self._events = events

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def __aiter__(self):
        for e in self._events:
            yield e

    async def get_final_message(self):
        msg = MagicMock()
        msg.usage.input_tokens = 12
        msg.usage.output_tokens = 7
        return msg


def _delta_event(text: str) -> MagicMock:
    e = MagicMock()
    e.type = "content_block_delta"
    e.delta = MagicMock()
    e.delta.type = "text_delta"
    e.delta.text = text
    return e


@pytest.mark.asyncio
async def test_claude_provider_streams_and_records_usage() -> None:
    events = [_delta_event("Hello"), _delta_event(", world")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(
        client=fake_client,
        model="claude-opus-4-7",
        pricing=pricing,
    )
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hello, world"
    assert result.text == "Hello, world"
    assert result.tokens_in == 12
    assert result.tokens_out == 7
    assert result.cost_usd == pytest.approx(12 / 1_000_000 * 15.0 + 7 / 1_000_000 * 75.0)
    fake_client.messages.stream.assert_called_once()
    kwargs = fake_client.messages.stream.call_args.kwargs
    assert kwargs["model"] == "claude-opus-4-7"
    assert kwargs["system"] == "be brief"
    assert kwargs["messages"][0]["role"] == "user"


@pytest.mark.asyncio
async def test_claude_provider_native_image_attaches_image_block() -> None:
    """Native mode: a PreparedFile with image/png becomes an image content block."""
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    events = [_delta_event("ok")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="img.png", original_name="img.png",
        mime="image/png", data=b"\x89PNG\r\n\x1a\nfake",
    ))

    received: list[str] = []
    await provider.stream(
        system="s", user_text="describe this image",
        prepared=prepared, on_token=received.append,
    )
    fake_client.messages.stream.assert_called_once()
    kwargs = fake_client.messages.stream.call_args.kwargs
    content = kwargs["messages"][0]["content"]
    image_blocks = [c for c in content if c.get("type") == "image"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["source"]["media_type"] == "image/png"
    # base64-encoded data
    import base64 as _b
    assert _b.b64decode(image_blocks[0]["source"]["data"]).startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_claude_provider_native_pdf_attaches_document_block() -> None:
    from knights.providers.base import PreparedInput
    from knights.files.passthrough import PreparedFile

    events = [_delta_event("ok")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing=pricing)

    prepared = PreparedInput(mode="native")
    prepared.files.append(PreparedFile(
        name="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", data=b"%PDF-1.4 fake",
    ))

    await provider.stream(
        system="s", user_text="summarize",
        prepared=prepared, on_token=lambda _: None,
    )
    kwargs = fake_client.messages.stream.call_args.kwargs
    content = kwargs["messages"][0]["content"]
    doc_blocks = [c for c in content if c.get("type") == "document"]
    assert len(doc_blocks) == 1
    assert doc_blocks[0]["source"]["media_type"] == "application/pdf"


@pytest.mark.asyncio
async def test_claude_provider_normalize_mode_uses_images_and_text_chunks() -> None:
    from knights.providers.base import PreparedInput

    events = [_delta_event("ok")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing=pricing)

    prepared = PreparedInput(mode="normalize")
    prepared.text_chunks.append("Page 1 text content")
    prepared.images.append((b"\x89PNG\r\n\x1a\nfake-page-render", "image/png"))

    await provider.stream(
        system="s", user_text="user question",
        prepared=prepared, on_token=lambda _: None,
    )
    kwargs = fake_client.messages.stream.call_args.kwargs
    content = kwargs["messages"][0]["content"]
    text_blocks = [c for c in content if c.get("type") == "text"]
    image_blocks = [c for c in content if c.get("type") == "image"]
    assert len(image_blocks) == 1
    # 2 text blocks: extracted text + user_text
    assert len(text_blocks) == 2
    assert text_blocks[0]["text"] == "Page 1 text content"
    assert text_blocks[-1]["text"] == "user question"


@pytest.mark.asyncio
async def test_claude_provider_native_mode_skips_normalize_images() -> None:
    """In native mode the runner doesn't populate prepared.images for PDFs;
    if it did (e.g., legacy code), claude.py shouldn't double-attach them."""
    from knights.providers.base import PreparedInput

    events = [_delta_event("ok")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing=pricing)

    prepared = PreparedInput(mode="native")
    # Should not be sent since mode is native:
    prepared.images.append((b"\x89PNG\r\n\x1a\ngarbage", "image/png"))

    await provider.stream(
        system="s", user_text="q",
        prepared=prepared, on_token=lambda _: None,
    )
    content = fake_client.messages.stream.call_args.kwargs["messages"][0]["content"]
    image_blocks = [c for c in content if c.get("type") == "image"]
    assert image_blocks == []  # native mode skips prepared.images


@pytest.mark.asyncio
async def test_claude_normalize_mode_preserves_image_mime() -> None:
    """JPEGs from prepared.images should be sent with media_type=image/jpeg, not image/png."""
    from knights.providers.base import PreparedInput

    events = [_delta_event("ok")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing=pricing)

    prepared = PreparedInput(mode="normalize")
    prepared.images.append((b"\xff\xd8\xff\xe0fakejpg", "image/jpeg"))

    await provider.stream(
        system="s", user_text="describe",
        prepared=prepared, on_token=lambda _: None,
    )
    content = fake_client.messages.stream.call_args.kwargs["messages"][0]["content"]
    image_blocks = [c for c in content if c.get("type") == "image"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["source"]["media_type"] == "image/jpeg"


@pytest.mark.asyncio
@pytest.mark.parametrize("requested, sent", [(1.5, 1.0), (0.3, 0.3)])
async def test_claude_caps_temperature_at_one(requested: float, sent: float) -> None:
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream([_delta_event("x")]))
    provider = ClaudeProvider(client=fake_client, model="claude-opus-4-7", pricing={})
    await provider.stream(system="s", user_text="u", prepared=PreparedInput(),
                          on_token=lambda _: None, temperature=requested)
    assert fake_client.messages.stream.call_args.kwargs["temperature"] == sent

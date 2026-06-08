import pytest
from knights.providers.base import PreparedInput, ProviderResult
from tests.fakes.provider import FakeProvider


def test_prepared_input_defaults_are_empty() -> None:
    p = PreparedInput()
    assert p.text_chunks == []
    assert p.images == []
    assert p.raw_files == []


@pytest.mark.asyncio
async def test_fake_provider_streams_scripted_tokens() -> None:
    fp = FakeProvider(name="fake-1", scripted=["hello", " ", "world"])
    received: list[str] = []
    result = await fp.stream(
        system="be brief",
        user_text="hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "hello world"
    assert isinstance(result, ProviderResult)
    assert result.text == "hello world"
    assert result.tokens_in > 0
    assert result.tokens_out > 0

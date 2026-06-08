import pytest
from knights.council.memory_suggest import (
    propose_memories, _parse_lines, _build_transcript,
)
from knights.providers.base import ProviderResult


def test_parse_lines_extracts_bullets() -> None:
    text = "- User prefers Python\n- Works in security\n- Lives in EU"
    assert _parse_lines(text) == [
        "User prefers Python",
        "Works in security",
        "Lives in EU",
    ]


def test_parse_lines_handles_none_marker() -> None:
    assert _parse_lines("none") == []
    assert _parse_lines("- none") == []


def test_parse_lines_dedupes() -> None:
    text = "- Same fact\n- Another\n- Same fact"
    assert _parse_lines(text) == ["Same fact", "Another"]


def test_parse_lines_caps_at_5() -> None:
    text = "\n".join(f"- fact {i}" for i in range(10))
    assert len(_parse_lines(text)) == 5


def test_parse_lines_accepts_asterisk_bullets() -> None:
    assert _parse_lines("* Star bullet") == ["Star bullet"]


def test_build_transcript_includes_query_and_answer() -> None:
    t = _build_transcript(query="What is X?", final_answer="X is Y")
    assert "What is X?" in t
    assert "X is Y" in t


def test_build_transcript_omits_empty_answer() -> None:
    t = _build_transcript(query="Q", final_answer="")
    assert "Q" in t
    # Should not have an empty "Final answer:" section
    assert "Final answer:\n\n" not in t


class _FakeChair:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False
    name = "fake-chair"

    def __init__(self, scripted: str | Exception):
        self._scripted = scripted

    async def stream(self, system, user_text, prepared, on_token):
        if isinstance(self._scripted, Exception):
            raise self._scripted
        return ProviderResult(
            text=self._scripted, tokens_in=10, tokens_out=20, cost_usd=0.0,
        )


@pytest.mark.asyncio
async def test_propose_memories_happy_path() -> None:
    chair = _FakeChair("- Fact one\n- Fact two")
    p = await propose_memories(
        query="What's my favorite editor?",
        final_answer="The user prefers Vim.",
        chair_provider=chair,
    )
    assert p.candidates == ["Fact one", "Fact two"]
    assert p.cost_usd == 0.0


@pytest.mark.asyncio
async def test_propose_memories_returns_empty_on_none() -> None:
    chair = _FakeChair("none")
    p = await propose_memories(
        query="Q", final_answer="A", chair_provider=chair,
    )
    assert p.candidates == []
    assert p.cost_usd == 0.0


@pytest.mark.asyncio
async def test_propose_memories_returns_cost_when_provider_charges() -> None:
    """Cost + tokens from the chair call must be returned so the runner can
    persist them as an auxiliary_calls row."""
    class _PaidChair(_FakeChair):
        async def stream(self, system, user_text, prepared, on_token):
            return ProviderResult(
                text="- A fact", tokens_in=100, tokens_out=20, cost_usd=0.42,
            )
    p = await propose_memories(
        query="Q", final_answer="A", chair_provider=_PaidChair("ignored"),
    )
    assert p.candidates == ["A fact"]
    assert p.cost_usd == 0.42
    assert p.tokens_in == 100
    assert p.tokens_out == 20


@pytest.mark.asyncio
async def test_propose_memories_swallows_chair_exception(caplog) -> None:
    import logging
    chair = _FakeChair(RuntimeError("rate limited"))
    with caplog.at_level(logging.WARNING):
        p = await propose_memories(
            query="Q", final_answer="A", chair_provider=chair,
        )
    assert p.candidates == []
    assert p.cost_usd == 0.0
    assert any("rate limited" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_propose_memories_does_not_swallow_cancelled_error() -> None:
    """CancelledError must propagate so the runner's /stop handler sees it.
    The previous tuple-returning version's docstring claimed "Never raises"
    which would have been a bug."""
    import asyncio
    class _CancelChair(_FakeChair):
        async def stream(self, system, user_text, prepared, on_token):
            raise asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await propose_memories(
            query="Q", final_answer="A", chair_provider=_CancelChair("ignored"),
        )

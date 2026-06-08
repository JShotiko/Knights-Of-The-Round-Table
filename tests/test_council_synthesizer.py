import pytest
from pathlib import Path
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.db import Database, FirstOpinion, RoundContribution, Session
from knights.council.synthesizer import synthesize, _split_minority


class _ChairProvider:
    """Fake provider that returns a scripted answer."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, response: str):
        self.name = name
        self._response = response

    async def stream(self, system, user_text, prepared, on_token):
        # Capture the prompt the chair received (test introspection):
        self.last_system = system
        self.last_user = user_text
        for ch in self._response:
            on_token(ch)
        return ProviderResult(
            text=self._response, tokens_in=50, tokens_out=80, cost_usd=0.05,
        )


def test_split_minority_extracts_section() -> None:
    main, minority = _split_minority(
        "The best answer is X.\n\nMinority view:\nGrok preferred Y."
    )
    assert main == "The best answer is X."
    assert minority == "Grok preferred Y."


def test_split_minority_no_section() -> None:
    main, minority = _split_minority("Just a synthesis with no section.")
    assert main == "Just a synthesis with no section."
    assert minority == ""


def test_split_minority_handles_markdown_heading() -> None:
    main, minority = _split_minority(
        "Synthesis text.\n\n## Minority view\nGrok dissented."
    )
    assert main == "Synthesis text."
    assert "Grok dissented." in minority


def test_split_minority_handles_bold_heading() -> None:
    """The chair sometimes formats the heading as **Minority view**."""
    main, minority = _split_minority(
        "Synthesis.\n\n**Minority view**\nGrok dissented."
    )
    assert main == "Synthesis."
    assert "Grok dissented." in minority


def test_split_minority_handles_bold_heading_with_colon() -> None:
    main, minority = _split_minority(
        "Synthesis.\n\n**Minority view:**\nGrok dissented."
    )
    assert "Grok dissented." in minority


def test_split_minority_handles_uppercase_em_dash() -> None:
    main, minority = _split_minority(
        "Synthesis.\n\nMINORITY VIEW —\nGrok dissented."
    )
    assert "Grok dissented." in minority


@pytest.mark.asyncio
async def test_synthesize_persists_row_and_streams_tokens(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="What's the best DB?", enabled_members=["x", "y"])
    db.create_session(s)

    first = [
        FirstOpinion(
            session_id=s.id, member_id="m1", real_model="x",
            content="Postgres", tokens_in=1, tokens_out=1, cost_usd=0.0,
        ),
        FirstOpinion(
            session_id=s.id, member_id="m2", real_model="y",
            content="Mongo", tokens_in=1, tokens_out=1, cost_usd=0.0,
        ),
    ]
    round1 = [
        RoundContribution(
            session_id=s.id, round_index=1, member_id="m1", label_this_round="A",
            position="Postgres", agree_with_consensus=False, dissent_reason="",
            confidence=8, citations=[], full_content="full m1",
            tokens_in=1, tokens_out=1, cost_usd=0.0,
        ),
        RoundContribution(
            session_id=s.id, round_index=1, member_id="m2", label_this_round="B",
            position="Mongo", agree_with_consensus=False, dissent_reason="schema-less wins",
            confidence=7, citations=[], full_content="full m2",
            tokens_in=1, tokens_out=1, cost_usd=0.0,
        ),
    ]

    chair = _ChairProvider(
        "claude-opus-4-7",
        "Postgres for relational data; Mongo for document workloads.\n\n"
        "Minority view:\nMongo proponent argued schema-less wins.",
    )
    received: list[str] = []

    syn = await synthesize(
        db=db, session=s, chair_provider=chair,
        first_opinions=first, rounds=[round1],
        member_id_to_real_model={"m1": "x", "m2": "y"},
        on_token=received.append,
    )

    # Persistence
    fetched = db.get_synthesis(s.id)
    assert fetched is not None
    assert "Postgres" in fetched.content
    assert "schema-less" in fetched.dissent_summary
    assert fetched.chair_model == "claude-opus-4-7"
    assert fetched.tokens_in == 50
    assert fetched.tokens_out == 80

    # Streaming
    assert "".join(received) == chair._response

    # Prompt construction (real model names visible to chair)
    assert "claude-opus-4-7" not in chair.last_user  # chair is a member, not necessarily named in transcript
    assert "[x]" in chair.last_user                  # first-opinion model bracket
    assert "Round 1" in chair.last_user
    assert "Final positions:" in chair.last_user
    assert "Minority view" in chair.last_user        # the instruction line

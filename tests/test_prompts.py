from knights.council.prompts import build_system_prompt


def test_build_system_prompt_contains_core_rules() -> None:
    p = build_system_prompt(memory="")
    assert "council" in p.lower()
    assert "anonymous" in p.lower()
    assert "JSON" in p


def test_build_system_prompt_requires_one_best_answer() -> None:
    """The system prompt must instruct models to commit to ONE best answer
    by default rather than hedging with multiple options. This prevents the
    common 8B-model failure mode of "depends on what you need: option A or B".
    """
    p = build_system_prompt(memory="").lower()
    assert "one best answer" in p or "one single best" in p
    # And it must say the rule can be relaxed if the user asks for alternatives.
    assert "explicitly" in p


def test_build_system_prompt_injects_memory() -> None:
    p = build_system_prompt(memory="- User prefers concise answers")
    assert "User prefers concise answers" in p


from knights.council.prompts import build_debate_user_message


def test_debate_message_includes_round_and_peer_context() -> None:
    msg = build_debate_user_message(
        round_index=2,
        peer_context="You: X\nMember A: Y",
        original_query="What's the best DB?",
    )
    assert "Round 2 standings:" in msg
    assert "You: X" in msg
    assert "Member A: Y" in msg
    assert "What's the best DB?" in msg


def test_debate_message_includes_json_template() -> None:
    msg = build_debate_user_message(
        round_index=1, peer_context="-", original_query="Q",
    )
    assert "```json" in msg
    assert '"position"' in msg
    assert '"agree_with_consensus"' in msg
    assert '"confidence"' in msg
    assert '"citations"' in msg


from knights.council.prompts import build_first_opinion_user_message


def test_first_opinion_message_requires_structured_json() -> None:
    """Round 0 must demand the same JSON-fenced format as later rounds so
    the UI can render every member's first opinion in one consistent layout
    (position → pros → cons → reasoning) instead of each model improvising."""
    msg = build_first_opinion_user_message(original_query="What's the best DB?")
    assert "What's the best DB?" in msg
    assert "```json" in msg
    assert '"position"' in msg
    assert '"pros"' in msg
    assert '"cons"' in msg
    assert '"free_text"' in msg
    # Round-0 specific fields are absent — no peers yet.
    assert '"agree_with_consensus"' not in msg
    assert '"citations"' not in msg


def test_first_opinion_message_renders_clarifications() -> None:
    msg = build_first_opinion_user_message(
        original_query="Pick a laptop",
        clarifications=[{"round_index": 1, "text": "Focus on battery life"}],
    )
    assert "Focus on battery life" in msg
    assert "before round 1" in msg


def test_debate_message_demands_citations_on_disagreement() -> None:
    msg = build_debate_user_message(
        round_index=1, peer_context="-", original_query="Q",
    )
    assert "cite the specific claim" in msg.lower()
    assert "Member" in msg  # the example "Member X's claim..." mention

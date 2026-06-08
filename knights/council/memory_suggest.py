from __future__ import annotations
import logging
from dataclasses import dataclass
from knights.providers.base import PreparedInput, Provider


log = logging.getLogger(__name__)


_PROMPT = """\
You are a memory curator for an LLM council. Based on the session below,
propose 0-3 SHORT durable facts about the user worth remembering across
future sessions (their role, preferences, ongoing projects). Avoid
session-specific details (the question they just asked, transient state).

Output format: one fact per line, prefixed with "- ".
If nothing meaningful, output exactly: none

Session:
{transcript}
"""


def _build_transcript(*, query: str, final_answer: str) -> str:
    parts = [f"User question:\n{query}\n"]
    if final_answer:
        parts.append(f"Final answer:\n{final_answer}")
    return "\n".join(parts)


def _parse_lines(text: str) -> list[str]:
    """Extract lines starting with '- ' (markdown bullets). Trim and dedupe."""
    seen: set[str] = set()
    out: list[str] = []
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("- "):
            content = line[2:].strip()
        elif line.startswith("* "):
            content = line[2:].strip()
        else:
            continue
        if content and content.lower() != "none" and content not in seen:
            seen.add(content)
            out.append(content)
    return out[:5]  # cap at 5 to bound cost


@dataclass(frozen=True)
class MemoryProposal:
    candidates: list[str]
    tokens_in: int
    tokens_out: int
    cost_usd: float

    @classmethod
    def empty(cls) -> "MemoryProposal":
        return cls(candidates=[], tokens_in=0, tokens_out=0, cost_usd=0.0)


async def propose_memories(
    *,
    query: str,
    final_answer: str,
    chair_provider: Provider,
) -> MemoryProposal:
    """Ask the chair LLM to propose memory candidates.

    Returns a ``MemoryProposal`` containing at most 5 short bullet contents
    (without the leading '- ') plus the chair call's token/cost usage, so the
    runner can persist it as an auxiliary_calls row (visible to the spend
    rollup and budget cap).

    On *exception* errors returns ``MemoryProposal.empty()`` and logs a warning.
    Does NOT catch ``asyncio.CancelledError`` — the caller is expected to wrap
    the await in a Task and handle cancellation explicitly. (Catching it here
    would swallow the runner's /stop signal.)
    """
    transcript = _build_transcript(query=query, final_answer=final_answer)
    prompt = _PROMPT.format(transcript=transcript)
    try:
        result = await chair_provider.stream(
            system="You are a memory curator. Be concise.",
            user_text=prompt,
            prepared=PreparedInput(),
            on_token=lambda _t: None,
        )
    except Exception as e:
        log.warning("propose_memories failed: %s", e)
        return MemoryProposal.empty()
    return MemoryProposal(
        candidates=_parse_lines(result.text),
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=result.cost_usd,
    )

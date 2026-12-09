from __future__ import annotations
import re
from typing import Callable
from knights.providers.base import PreparedInput, Provider
from knights.storage.db import (
    Database,
    FirstOpinion,
    RoundContribution,
    Session,
    Synthesis,
)


_CHAIR_SYSTEM = (
    "You are the chair of an LLM council. The council debated a question "
    "across several rounds and did not reach unanimous agreement. Your job "
    "is to synthesize the strongest answer from the debate and call out the "
    "dissenting positions cleanly."
)


def _build_transcript(
    *,
    query: str,
    first_opinions: list[FirstOpinion],
    rounds: list[list[RoundContribution]],
) -> str:
    parts: list[str] = [f"Original question:\n{query}\n"]
    parts.append("=== Round 0 — First Opinions ===")
    for op in first_opinions:
        parts.append(f"[{op.real_model}]\n{op.content}\n")
    for i, round_contribs in enumerate(rounds, start=1):
        parts.append(f"=== Round {i} ===")
        for c in round_contribs:
            if not c.position:
                parts.append(f"[{c.member_id}] (no response this round)\n")
                continue
            vote = "AGREE" if c.agree_with_consensus else "DISAGREE"
            dissent = f' — dissent: "{c.dissent_reason}"' if c.dissent_reason else ""
            parts.append(
                f"[{c.member_id}] vote={vote} conf={c.confidence}{dissent}\n"
                f"position: {c.position}\n"
                f"reasoning:\n{c.full_content}\n"
            )
    return "\n".join(parts)


def _build_chair_prompt(
    *,
    query: str,
    first_opinions: list[FirstOpinion],
    rounds: list[list[RoundContribution]],
    member_id_to_real_model: dict[str, str],
) -> str:
    # Note: member_ids and real model names are deliberately surfaced to the
    # chair. Anonymization is a debate-time property (members can't see each
    # other's identities while voting) — the chair sees everything so it can
    # attribute synthesis cleanly. Don't anonymize here.
    transcript = _build_transcript(
        query=query, first_opinions=first_opinions, rounds=rounds,
    )
    if rounds:
        final_round = rounds[-1]
        final_section = ["Final positions:"]
        for c in final_round:
            if not c.position:
                continue  # failed member: not a position, not a minority view
            real = member_id_to_real_model.get(c.member_id, c.member_id)
            vote = "agree" if c.agree_with_consensus else "disagree"
            final_section.append(
                f"- {real} ({c.member_id}): {c.position} "
                f"(vote: {vote}, confidence {c.confidence})"
            )
        final_block = "\n".join(final_section)
    else:
        final_block = ""
    return (
        f"{transcript}\n\n"
        f"{final_block}\n\n"
        "Produce two sections:\n"
        "1. SYNTHESIS — the best answer that integrates the strongest points.\n"
        "2. MINORITY VIEW — dissenting positions and the reasons given.\n"
        "Begin the second section with the literal heading 'Minority view:'."
    )


# Tolerant minority-view heading parser. Accepts:
#   - "Minority view:"            (the prompt-instructed form)
#   - "## Minority View"          (markdown header)
#   - "**Minority view**"         (bolded, with or without trailing colon)
#   - "MINORITY VIEW —"           (uppercase, em-dash)
# The heading must be on its own line (no inline mentions like "see the
# minority view below" anywhere in the body trigger the split).
_MINORITY_RE = re.compile(
    r"(?im)"
    r"^\s*"
    r"(?:#+\s*)?"            # optional markdown heading
    r"(?:\*\*\s*)?"          # optional bold open
    r"minority\s+view"
    r"(?:\s*[:\-—])?"        # optional colon/dash inside bold (**Minority view:**)
    r"(?:\s*\*\*)?"          # optional bold close
    r"\s*[:\-—]?"            # optional colon/dash outside bold (**Minority view**:)
    r"\s*$",
)


def _split_minority(content: str) -> tuple[str, str]:
    """Split content into (main, minority).

    If no heading is found, return (full_content, "") — i.e. assume the chair
    forgot the heading and treat everything as the synthesis. (Previously this
    returned ("", content), which dropped the entire synthesis if the heading
    was absent — a worse failure mode than just missing the minority section.)
    """
    m = _MINORITY_RE.search(content)
    if m is None:
        return content.strip(), ""
    main = content[: m.start()].rstrip()
    minority = content[m.end():].strip()
    return main, minority


async def synthesize(
    *,
    db: Database,
    session: Session,
    chair_provider: Provider,
    first_opinions: list[FirstOpinion],
    rounds: list[list[RoundContribution]],
    member_id_to_real_model: dict[str, str],
    on_token: Callable[[str], None],
) -> Synthesis:
    user_msg = _build_chair_prompt(
        query=session.query,
        first_opinions=first_opinions,
        rounds=rounds,
        member_id_to_real_model=member_id_to_real_model,
    )
    result = await chair_provider.stream(
        system=_CHAIR_SYSTEM,
        user_text=user_msg,
        prepared=PreparedInput(),
        on_token=on_token,
    )
    main, minority = _split_minority(result.text)
    syn = Synthesis(
        session_id=session.id,
        content=main,
        dissent_summary=minority,
        chair_model=chair_provider.name,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=result.cost_usd,
    )
    db.save_synthesis(syn)
    return syn

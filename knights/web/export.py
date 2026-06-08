from __future__ import annotations
from knights.storage.db import (
    Session, FirstOpinion, RoundContribution, Synthesis, SessionFile,
)


def render_markdown(
    *,
    session: Session,
    first_opinions: list[FirstOpinion],
    rounds: list[list[RoundContribution]],
    label_maps: dict[int, dict[str, str]],
    synthesis: Synthesis | None,
    session_files: list[SessionFile],
) -> str:
    lines: list[str] = []
    lines.append(f"# {session.title or session.query[:80]}")
    lines.append("")
    lines.append(f"**Query:** {session.query}")
    lines.append(f"**Status:** {session.status} · **Stop reason:** {session.stop_reason or '-'}")
    lines.append(f"**Date:** {session.created_at}")
    lines.append(f"**Members:** {', '.join(session.enabled_members)}")
    lines.append(f"**Total cost:** ${session.total_cost_usd:.4f}")
    lines.append("")

    if session_files:
        lines.append("## Attached files")
        for f in session_files:
            lines.append(f"- `{f.original_name}` ({f.mime}, {f.size_bytes} bytes)")
        lines.append("")

    if first_opinions:
        lines.append("## Round 0 — First Opinions")
        lines.append("")
        for op in first_opinions:
            lines.append(f"### {op.real_model}")
            lines.append("")
            lines.append(op.content)
            lines.append("")

    for i, round_contribs in enumerate(rounds, start=1):
        lines.append(f"## Round {i}")
        lm = label_maps.get(i)
        if lm:
            mapping_str = ", ".join(f"{mid} → {label}" for mid, label in sorted(lm.items()))
            lines.append(f"**Label map:** {mapping_str}")
            lines.append("")
        for c in sorted(round_contribs, key=lambda x: x.label_this_round):
            real = next(
                (op.real_model for op in first_opinions if op.member_id == c.member_id),
                c.member_id,
            )
            vote = "agree" if c.agree_with_consensus else "disagree"
            lines.append(f"### {real} (Member {c.label_this_round})")
            lines.append(f"- **Vote:** {vote} · **Confidence:** {c.confidence}")
            if c.position:
                lines.append(f"- **Position:** {c.position}")
            if c.dissent_reason:
                lines.append(f"- **Dissent:** {c.dissent_reason}")
            if c.citations:
                lines.append("- **Citations:**")
                for cit in c.citations:
                    lines.append(f"  - {cit}")
            lines.append("")
            if c.full_content:
                lines.append(c.full_content)
                lines.append("")

    if synthesis:
        heading = "Consensus" if session.stop_reason == "consensus" else f"Synthesis ({session.stop_reason})"
        lines.append(f"## {heading}")
        lines.append("")
        lines.append(synthesis.content)
        lines.append("")
        if synthesis.dissent_summary:
            lines.append("### Minority view")
            lines.append("")
            lines.append(synthesis.dissent_summary)
            lines.append("")

    return "\n".join(lines)

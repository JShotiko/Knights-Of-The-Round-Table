from __future__ import annotations
import random


def shuffle_labels(member_ids: list[str], seed: int | None = None) -> dict[str, str]:
    """Return {member_id: label} where labels are A, B, C, ... randomly
    assigned. seed lets tests pin the order."""
    labels = [chr(ord('A') + i) for i in range(len(member_ids))]
    rng = random.Random(seed) if seed is not None else random
    rng.shuffle(labels)
    return dict(zip(member_ids, labels))


def render_peer_context(
    *,
    label_map: dict[str, str],
    self_id: str,
    last_contributions: dict[str, dict],
) -> str:
    """Build the per-member peer-context block.

    label_map: {member_id: label} for THIS round (already shuffled).
    self_id: the member receiving this prompt.
    last_contributions: {member_id: {position, agree_with_consensus,
                                     dissent_reason, confidence}}
                        — positions from the most recent prior round.
    """
    lines: list[str] = []
    if self_id in last_contributions:
        s = last_contributions[self_id]
        if not s.get("position"):
            lines.append("You: (you gave no answer last round)")
        # `confidence is None` signals "no prior vote yet" (round 0 → round 1)
        # and suppresses the misleading "(vote: disagree, confidence 5)" tail.
        elif s.get("confidence") is None:
            lines.append(f"You: {s.get('position', '')} (initial answer)")
        else:
            vote = "agree" if s.get("agree_with_consensus") else "disagree"
            lines.append(
                f"You: {s.get('position', '')} "
                f"(your last vote: {vote}, confidence {s.get('confidence', 0)})"
            )
    # Peers ordered alphabetically by label so output is stable per round.
    peer_items = [
        (mid, label) for mid, label in label_map.items() if mid != self_id
    ]
    peer_items.sort(key=lambda kv: kv[1])
    for mid, label in peer_items:
        c = last_contributions.get(mid)
        if c is None:
            continue
        # Empty position = provider error or unparseable reply. Its
        # dissent_reason holds the raw error, which can name the real model.
        if not c.get("position"):
            lines.append(f"Member {label}: (no response this round)")
            continue
        if c.get("confidence") is None:
            lines.append(
                f"Member {label}: {c.get('position', '')} (initial answer)"
            )
            continue
        vote = "agree" if c.get("agree_with_consensus") else "disagree"
        dissent = (
            f', dissent: "{c["dissent_reason"]}"'
            if c.get("dissent_reason")
            else ""
        )
        lines.append(
            f"Member {label}: {c.get('position', '')} "
            f"(vote: {vote}{dissent}, confidence {c.get('confidence', 0)})"
        )
    return "\n".join(lines)

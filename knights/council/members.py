from __future__ import annotations


def assign_member_ids(enabled_members: list[str]) -> dict[str, str]:
    """Map stable per-session member ids (m1, m2, ...) to model names,
    preserving the user's input order.

    Why this works: enabled_members is immutable post-create — it's a copy
    stored on the Session row. Duplicate model names are intentional (same
    model can appear with different roles), and member_ids stay stable
    because they're generated from list indices that never shift.
    """
    return {f"m{i + 1}": model for i, model in enumerate(enabled_members)}

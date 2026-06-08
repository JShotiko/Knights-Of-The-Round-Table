from __future__ import annotations
from difflib import SequenceMatcher


def has_stagnated(
    current: dict[str, str],
    previous: dict[str, str],
    *,
    threshold: float = 0.92,
) -> bool:
    """True iff every member's position is at or above `threshold` similarity
    to their previous-round position. Empty dicts or mismatched member sets
    are treated as 'not stagnated' (need real evidence to stop)."""
    if not current or not previous:
        return False
    if set(current) != set(previous):
        return False
    for mid, now in current.items():
        ratio = SequenceMatcher(None, now or "", previous.get(mid) or "").ratio()
        if ratio < threshold:
            return False
    return True

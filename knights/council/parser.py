from __future__ import annotations
import json
import re
from dataclasses import dataclass


@dataclass
class ParsedContribution:
    position: str
    agree_with_consensus: bool
    dissent_reason: str
    confidence: int
    citations: list[str]
    pros: list[str]
    cons: list[str]
    free_text: str
    parse_ok: bool


# A code fence (```json, ```JSON, bare ```) directly followed by a JSON object.
_FENCED_RE = re.compile(r"```[ \t]*(?:json)?\s*(?=\{)", re.IGNORECASE)


def _as_agree(val: object) -> bool:
    # bool("false") is True — only a real true (or the string "true") counts.
    return val is True or (isinstance(val, str) and val.strip().lower() == "true")


def _as_confidence(val: object) -> int:
    try:
        n = int(float(val))  # "7", 7.6 -> 7
    except (TypeError, ValueError):
        return 0  # "8/10", "high", None
    return max(0, min(10, n))


def _failure(content: str) -> ParsedContribution:
    return ParsedContribution(
        position="",
        agree_with_consensus=False,
        dissent_reason="parse_error",
        confidence=0,
        citations=[],
        pros=[],
        cons=[],
        free_text=content,
        parse_ok=False,
    )


def _scan_balanced_object(s: str, start: int) -> int | None:
    """Return the index just past the matching '}' for the '{' at `start`,
    or None if unbalanced. Respects strings (incl. escaped quotes)."""
    if start >= len(s) or s[start] != "{":
        return None
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def parse_contribution(content: str) -> ParsedContribution:
    # Try fenced ```json ... ``` block first.
    json_text: str | None = None
    block_start: int = -1
    block_end: int = -1
    fence = _FENCED_RE.search(content)
    if fence is not None:
        brace_start = content.find("{", fence.end())
        if brace_start != -1:
            end = _scan_balanced_object(content, brace_start)
            if end is not None:
                json_text = content[brace_start:end]
                block_start = fence.start()
                # Skip the trailing ``` if present.
                close = content.find("```", end)
                block_end = close + 3 if close != -1 else end
    # Fallback: a bare top-level JSON object at the start.
    if json_text is None:
        stripped = content.lstrip()
        if stripped.startswith("{"):
            offset = len(content) - len(stripped)
            end = _scan_balanced_object(content, offset)
            if end is not None:
                json_text = content[offset:end]
                block_start = 0
                block_end = end

    if json_text is None:
        return _failure(content)
    try:
        data = json.loads(json_text)
    except json.JSONDecodeError:
        return _failure(content)

    free_text = (content[:block_start] + content[block_end:]).strip()

    def _coerce_string_list(val) -> list[str]:
        # Guard against models that emit a scalar (e.g. a single string)
        # where we expect a list — iterating a string would yield individual
        # characters, which is obviously wrong.
        if not isinstance(val, list):
            return []
        return [str(x) for x in val]

    return ParsedContribution(
        position=str(data.get("position", "")),
        agree_with_consensus=_as_agree(data.get("agree_with_consensus")),
        dissent_reason=str(data.get("dissent_reason") or ""),
        confidence=_as_confidence(data.get("confidence")),
        citations=_coerce_string_list(data.get("citations")),
        # Pros: reasons FOR the chosen position. Cons: acknowledged drawbacks
        # of the chosen position / reasons an alternative could have won.
        # Both are optional — models that don't emit them get empty lists.
        pros=_coerce_string_list(data.get("pros")),
        cons=_coerce_string_list(data.get("cons")),
        free_text=free_text,
        parse_ok=True,
    )

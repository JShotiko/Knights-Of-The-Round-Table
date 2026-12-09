from __future__ import annotations


_BASE = """You are a member of an LLM council. Other members are anonymous; you are also \
anonymous to them. Do NOT reveal which model you are or speculate about which model \
wrote any peer response. Argue from substance, not style.

ANSWER FORMAT — commit to ONE best answer.
Unless the user EXPLICITLY asks for multiple options ("rank the top 3", "give me a \
few alternatives", "list 2-3 candidates"), you must commit to ONE single best \
recommendation. Do not hedge with "depends on what you mean by X" or list \
alternatives "if you prefer Y". Pick the one you believe is genuinely best for the \
user's situation and defend it. Acknowledged drawbacks of your pick go in the cons \
list — that's where alternative considerations belong, not as parallel \
recommendations in the position itself.

In EVERY round including the first, output a fenced JSON block FIRST. The first \
round (no peers yet) uses a shorter schema:
```json
{ "position": "...", "pros": ["..."], "cons": ["..."], "free_text": "..." }
```
Every subsequent debate round uses the longer schema:
```json
{ "position": "...", "agree_with_consensus": true/false, \
"dissent_reason": null|"...", "confidence": 1-10, \
"citations": ["specific peer claim you reference"], \
"pros": ["..."], "cons": ["..."], "free_text": "..." }
```
When disagreeing, cite the specific claim you disagree with: \
"Member X's claim that ... is incorrect because ...".
"""


def build_system_prompt(*, memory: str, template: str | None = None) -> str:
    """Compose the system prompt.

    template: if provided and non-empty, replaces _BASE. The placeholder
    ``{memory}`` (if present) is substituted with the memory text; otherwise
    memory is injected as a separate prefix block (existing behavior).
    """
    base = template if template else _BASE
    parts: list[str] = []
    if "{memory}" in base:
        memory_block = memory.strip()
        base = base.replace("{memory}", memory_block)
        parts.append(base)
    else:
        if memory.strip():
            parts.append("Persistent context about the user:\n" + memory.strip())
        parts.append(base)
    return "\n\n".join(parts)


_ROLE_TEXT = {
    "skeptic": (
        "\n\nYou are the council's skeptic. Probe assumptions, demand evidence, "
        "and raise plausible counter-examples before agreeing."
    ),
    "advocate": (
        "\n\nYou are the council's advocate. Argue strongly for the position "
        "you judge most likely correct; defend it with concrete reasons."
    ),
    "domain-expert": (
        "\n\nYou are the council's domain expert. Bring specialized knowledge "
        "to bear and correct vague or imprecise claims with specifics."
    ),
}

_DA_TEXT = (
    "\n\nYour additional duty in this council: actively probe weaknesses in "
    "any forming consensus, even positions you yourself find compelling. "
    "Steelman the opposition. Your job is to stress-test, not to ratify."
)


def per_member_system_prompt(
    base: str, role: str | None, is_devils_advocate: bool
) -> str:
    """Append per-member role text and devil's-advocate text to the base
    system prompt. Unknown / 'default' / falsy roles are no-ops."""
    out = base
    if role and role in _ROLE_TEXT:
        out += _ROLE_TEXT[role]
    if is_devils_advocate:
        out += _DA_TEXT
    return out


def build_first_opinion_user_message(
    *,
    original_query: str,
    clarifications: list[dict] | None = None,
    vision_context: str = "",
) -> str:
    """Build the user-side first-opinion message for round 0. Asks for the
    same JSON-fenced structure as later debate rounds, minus the
    consensus/citations/confidence fields that don't apply before peers
    have spoken. The structured shape lets the UI render every member's
    first impression in the same layout (position / pros / cons / reasoning)
    rather than each model picking its own format."""
    parts = [f"Original question:\n{original_query}"]
    if vision_context:
        parts.append("\n" + vision_context)
    if clarifications:
        clarif_lines = ["", "User clarifications added during this debate:"]
        for c in clarifications:
            r = c.get("round_index", "?")
            txt = c.get("text", "")
            clarif_lines.append(f"  [before round {r}] {txt}")
        clarif_lines.append("Treat these as binding additional constraints alongside the original question.")
        parts.append("\n".join(clarif_lines))
    parts.append(
        "\nThis is your FIRST opinion — no peers have spoken yet. Commit to "
        "ONE best answer.\n\n"
        "Output a fenced JSON block FIRST:\n"
        "```json\n"
        '{ "position": "...",\n'
        '  "pros": ["concrete reason FOR your position", "another one", ...],\n'
        '  "cons": ["concrete drawback of YOUR position or strength of an alternative", ...],\n'
        '  "free_text": "Your reasoning in prose — why this is the right answer." }\n'
        "```\n"
        "\n"
        "Rules:\n"
        '- position: ONE answer, not a list of options. No "depends on X" hedging.\n'
        '- pros: 2-4 short, concrete reasons your choice is right (not vague platitudes).\n'
        '- cons: 1-3 honest acknowledgements — drawbacks of your choice OR strengths of '
        "alternatives that you considered but rejected. NEVER leave this empty unless your "
        "choice is genuinely flawless (it rarely is).\n"
        '- free_text: your reasoning. Plain prose — no extra JSON, no markdown headers.'
    )
    return "\n".join(parts)


def build_debate_user_message(
    *,
    round_index: int,
    peer_context: str,
    original_query: str,
    clarifications: list[dict] | None = None,
    vision_context: str = "",
) -> str:
    """Build the user-side debate message for round N.

    `clarifications` (optional) is a list of `{round_index, text}` dicts
    representing all user-added clarifications applicable up to AND including
    this round. They're rendered as a "User added context" block immediately
    after the original question so the model treats them as binding new
    constraints, not retconned history.
    """
    parts = [f"Original question:\n{original_query}"]
    if vision_context:
        parts.append("\n" + vision_context)
    if clarifications:
        clarif_lines = ["", "User clarifications added during this debate:"]
        for c in clarifications:
            r = c.get("round_index", "?")
            txt = c.get("text", "")
            clarif_lines.append(f"  [before round {r}] {txt}")
        clarif_lines.append("Treat these as binding additional constraints alongside the original question.")
        parts.append("\n".join(clarif_lines))
    parts.append(f"\nRound {round_index} standings:\n{peer_context}")
    parts.append(
        "\nRe-evaluate. Update your position if peers raised valid points; "
        "defend it with new arguments if not.\n\n"
        "Output a fenced JSON block FIRST:\n"
        "```json\n"
        '{ "position": "...",\n'
        '  "agree_with_consensus": true|false,\n'
        '  "dissent_reason": null|"...",\n'
        '  "confidence": 1-10,\n'
        '  "citations": ["specific peer claim you reference, if any"],\n'
        '  "pros": ["concrete reason FOR your position", "another one", ...],\n'
        '  "cons": ["concrete drawback of YOUR position or strength of an alternative", ...]}\n'
        "```\n"
        "Then your reasoning.\n"
        "\n"
        "Rules:\n"
        '- agree_with_consensus: true only if your position is the same answer most '
        "members hold in the standings above; false if you hold a different answer.\n"
        '- pros: 2-4 short, concrete reasons your choice is right (not vague platitudes).\n'
        '- cons: 1-3 honest acknowledgements — drawbacks of your choice OR strengths of '
        "alternatives that you considered but rejected. NEVER leave this empty unless your "
        "choice is genuinely flawless (it rarely is).\n"
        '- When disagreeing with a peer, cite the specific claim: '
        '"Member X\'s claim that ... is incorrect because ..."'
    )
    return "\n".join(parts)

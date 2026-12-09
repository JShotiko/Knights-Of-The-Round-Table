from __future__ import annotations
import asyncio
from dataclasses import dataclass
from typing import Awaitable, Callable
from knights.council.anonymizer import render_peer_context
from knights.council.parser import parse_contribution
from knights.council.prompts import (
    build_debate_user_message,
    build_first_opinion_user_message,
    per_member_system_prompt,
)
from knights.providers.base import PreparedInput, Provider, ProviderResult
from knights.storage.db import Database, FirstOpinion, RoundContribution, Session


@dataclass
class OrchestratorContext:
    db: Database
    system_prompt: str


TokenCallback = Callable[[str, str], None]  # (member_id, text)
DebateTokenCallback = Callable[[str, int, str], None]
# (member_id, round_index, text)


async def run_first_opinion(
    *,
    ctx: OrchestratorContext,
    session: Session,
    member_id: str,
    provider: Provider,
    prepared: PreparedInput,
    on_token: TokenCallback,
    role: str | None = None,
    temperature: float | None = None,
    clarifications: list[dict] | None = None,
    vision_context: str = "",
) -> FirstOpinion:
    def fwd(text: str) -> None:
        on_token(member_id, text)

    # Round 0: apply role text but NOT devil's-advocate text (the DA paragraph
    # is about probing forming consensus, which only makes sense once peers
    # have spoken).
    member_system = per_member_system_prompt(
        ctx.system_prompt, role=role, is_devils_advocate=False,
    )
    user_message = build_first_opinion_user_message(
        original_query=session.query,
        clarifications=clarifications,
        vision_context=vision_context,
    )
    extra: dict = {}
    if temperature is not None:
        extra["temperature"] = temperature
    result = await provider.stream(
        system=member_system,
        user_text=user_message,
        prepared=prepared,
        on_token=fwd,
        **extra,
    )
    op = FirstOpinion(
        session_id=session.id,
        member_id=member_id,
        real_model=provider.name,
        content=result.text,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=result.cost_usd,
    )
    ctx.db.save_first_opinion(op)
    return op


async def _provider_call(
    provider: Provider,
    system: str,
    user_text: str,
    member_id: str,
    round_index: int,
    on_token: DebateTokenCallback,
    prepared: PreparedInput | None = None,
    temperature: float | None = None,
) -> ProviderResult:
    def fwd(text: str) -> None:
        on_token(member_id, round_index, text)

    extra: dict = {}
    if temperature is not None:
        extra["temperature"] = temperature
    return await provider.stream(
        system=system,
        user_text=user_text,
        prepared=prepared if prepared is not None else PreparedInput(),
        on_token=fwd,
        **extra,
    )


async def run_debate_round(
    *,
    ctx: OrchestratorContext,
    session: Session,
    round_index: int,
    member_map: dict[str, str],          # {member_id: model_name}
    label_map: dict[str, str],           # {member_id: label} for THIS round
    last_contribs: dict[str, dict],      # {member_id: {position, agree_with_consensus, ...}}
    providers: dict[str, Provider],
    on_token: DebateTokenCallback,
    on_member_finished: Callable[[str, RoundContribution], Awaitable[None]] | None = None,
    prepared: PreparedInput | None = None,
    roles: dict[str, str] | None = None,                  # {member_id: role}
    temperatures: dict[str, float] | None = None,         # {member_id: temp}
    devils_advocate_member_id: str | None = None,
    # User-added clarifications applicable to this round (carry-forward).
    # List of {round_index, text} dicts ordered chronologically.
    clarifications: list[dict] | None = None,
    # Pre-rendered vision-pre-pass context (from
    # render_vision_summaries_for_prompt) — injected into every member's
    # user message so text-only models know what's in the uploaded images.
    vision_context: str = "",
    # Optional: register each per-member task so the runner's /stop handler
    # can cancel in-flight provider streams. None = no registration.
    on_tasks_started: Callable[[list[asyncio.Task]], None] | None = None,
) -> dict[str, RoundContribution]:
    """Run one debate round across all members in parallel and persist results.
    Retries once per member on JSON parse failure."""
    db = ctx.db
    if prepared is None:
        prepared = PreparedInput()
    roles = roles or {}
    temperatures = temperatures or {}

    async def run_one(member_id: str) -> RoundContribution:
        provider = providers[member_id]
        peer_ctx = render_peer_context(
            label_map=label_map,
            self_id=member_id,
            last_contributions=last_contribs,
        )
        user_msg = build_debate_user_message(
            round_index=round_index,
            peer_context=peer_ctx,
            original_query=session.query,
            clarifications=clarifications,
            vision_context=vision_context,
        )
        member_system = per_member_system_prompt(
            ctx.system_prompt,
            role=roles.get(member_id),
            is_devils_advocate=(member_id == devils_advocate_member_id),
        )
        member_temp = temperatures.get(member_id)
        result = await _provider_call(
            provider, member_system, user_msg,
            member_id, round_index, on_token, prepared,
            temperature=member_temp,
        )
        parsed = parse_contribution(result.text)
        calls = [result]  # both attempts are billed, so both are counted

        if not parsed.parse_ok:
            retry_user_msg = (
                user_msg
                + "\n\nYour previous response was malformed (could not parse "
                "the JSON block). Please re-emit your answer starting with "
                "the fenced JSON block."
            )
            result = await _provider_call(
                provider, member_system, retry_user_msg,
                member_id, round_index, on_token, prepared,
                temperature=member_temp,
            )
            calls.append(result)
            parsed = parse_contribution(result.text)

        contrib = RoundContribution(
            session_id=session.id,
            round_index=round_index,
            member_id=member_id,
            real_model=provider.name,
            label_this_round=label_map.get(member_id, "?"),
            position=parsed.position,
            agree_with_consensus=parsed.agree_with_consensus,
            dissent_reason=parsed.dissent_reason,
            confidence=parsed.confidence,
            citations=parsed.citations,
            pros=parsed.pros,
            cons=parsed.cons,
            full_content=result.text,
            tokens_in=sum(c.tokens_in for c in calls),
            tokens_out=sum(c.tokens_out for c in calls),
            cost_usd=sum(c.cost_usd for c in calls),
        )
        db.save_round_contribution(contrib)
        if on_member_finished:
            await on_member_finished(member_id, contrib)
        return contrib

    tasks = [asyncio.create_task(run_one(mid)) for mid in member_map.keys()]
    if on_tasks_started:
        on_tasks_started(tasks)
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: dict[str, RoundContribution] = {}
    for mid, result in zip(member_map.keys(), results):
        if isinstance(result, BaseException):
            # Persist a placeholder so the orchestrator's stop-condition
            # logic still has a row for this member.
            stub = RoundContribution(
                session_id=session.id,
                round_index=round_index,
                member_id=mid,
                real_model=member_map[mid],
                label_this_round=label_map.get(mid, "?"),
                position="",
                agree_with_consensus=False,
                dissent_reason=f"provider_error: {result}",
                confidence=0,
                citations=[],
                full_content="",
                tokens_in=0,
                tokens_out=0,
                cost_usd=0.0,
            )
            db.save_round_contribution(stub)
            out[mid] = stub
        else:
            out[mid] = result
    return out

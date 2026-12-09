from __future__ import annotations
import asyncio
import logging
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator
from knights.providers.base import PreparedInput, Provider


log = logging.getLogger(__name__)
from knights.council.anonymizer import shuffle_labels
from knights.council.orchestrator import (
    OrchestratorContext,
    run_first_opinion,
    run_debate_round,
)
from knights.council.prompts import build_system_prompt
from knights.council.stagnation import has_stagnated
from knights.council.synthesizer import synthesize
from knights.storage.db import Database, FirstOpinion, RoundContribution, Session
from knights.storage.pricing import ModelPrice
from knights.storage.settings import Settings


def build_provider(
    model_name: str,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
    settings: Settings,
) -> Provider:
    """Slice 2: dispatch by family from settings."""
    from knights.providers import build_provider as registry_build
    cfg = settings.models.get(model_name)
    if cfg is None:
        raise ValueError(f"Unknown model: {model_name}")
    provider = registry_build(cfg.provider, model_name, secrets, pricing)
    # Per-model vision override — the provider class has a family-wide default
    # (Ollama: False, Claude/OpenAI/Gemini/Grok: True), but the user can opt a
    # specific model in or out from Settings → Models (e.g. enabling vision on
    # `llama3.2-vision:11b` even though OllamaProvider defaults to text-only).
    provider.supports_native_images = cfg.supports_vision
    return provider


@dataclass
class RunBus:
    """Per-session pub/sub for SSE events. The producer publishes events and
    calls close() when done; every SSE viewer drains its own queue, so two tabs
    both see every event.

    A viewer that joins mid-run first gets `recent`: the latest round_finished
    event and everything after it (the in-flight round's tokens). Older rounds
    come from the page's REST load, so replaying them would double-apply.

    Also carries the live-cancellation channel: the /stop handler sets
    cancel_event AND cancels any tasks in inflight_tasks, which propagates
    CancelledError into the provider's httpx call and through the orchestrator.
    """
    subscribers: set[asyncio.Queue[dict | None]] = field(default_factory=set)
    recent: list[dict] = field(default_factory=list)
    closed: bool = False
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    inflight_tasks: set[asyncio.Task] = field(default_factory=set)
    # The round currently being worked on by the runner. None during round 0
    # (first opinions) and between rounds. Set at round-N start, cleared at
    # round end. Used by the clarification endpoint to compute the correct
    # "next round" — clarifications submitted mid-round 2 should target
    # round 3, not round 2 (which is already locked in flight).
    current_round: int | None = None
    # Captured at construction time (in async context). Used by request_cancel
    # to dispatch back to the correct loop when called from a sync request
    # handler running on Starlette's threadpool.
    loop: asyncio.AbstractEventLoop | None = None

    def __post_init__(self) -> None:
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None  # constructed outside a loop (tests, etc.)

    def publish(self, event: dict) -> None:
        """Send an event to every viewer. Sync, so token callbacks can call it."""
        if event.get("event") == "round_finished":
            self.recent = []
        self.recent.append(event)
        for q in self.subscribers:
            q.put_nowait(event)  # unbounded queues: never blocks

    async def push(self, event: dict) -> None:
        self.publish(event)

    def close(self) -> None:
        self.closed = True
        for q in self.subscribers:
            q.put_nowait(None)

    async def drain(self) -> AsyncIterator[dict]:
        # No await between copying `recent` and subscribing, so no event can
        # slip in between the replay and the live stream.
        q: asyncio.Queue[dict | None] = asyncio.Queue()
        for evt in self.recent:
            q.put_nowait(evt)
        if self.closed:
            q.put_nowait(None)
        self.subscribers.add(q)
        try:
            while (evt := await q.get()) is not None:
                yield evt
        finally:
            self.subscribers.discard(q)

    def _do_cancel(self) -> None:
        self.cancel_event.set()
        for t in list(self.inflight_tasks):
            t.cancel()

    def request_cancel(self) -> None:
        """Set the cancel flag and cancel any in-flight provider tasks.

        Safe to call from a sync request handler (Starlette threadpool):
        asyncio.Event.set and Task.cancel are not thread-safe, so we marshal
        the work back onto the bus's owning loop.
        """
        if self.loop is not None and self.loop.is_running():
            self.loop.call_soon_threadsafe(self._do_cancel)
        else:
            # Fallback: same loop, or no loop at all (test setups).
            self._do_cancel()


# Module-level registry of active session buses.
_BUSES: dict[str, RunBus] = {}
_BUS_GRACE_SECONDS = 30  # how long to keep a finished bus around for late SSE consumers
_running_tasks: set[asyncio.Task] = set()


def register_bus(session_id: str) -> RunBus:
    """Create and register the bus synchronously, before scheduling run_session.
    The SSE GET handler can race the background task; pre-registering avoids 404s."""
    bus = RunBus()
    _BUSES[session_id] = bus
    return bus


def get_bus(session_id: str) -> RunBus | None:
    return _BUSES.get(session_id)


def track_task(task: asyncio.Task) -> None:
    """Hold a strong reference to a fire-and-forget task so its exceptions
    don't get silently dropped by GC."""
    _running_tasks.add(task)
    task.add_done_callback(_running_tasks.discard)


async def cleanup_bus_after(session_id: str) -> None:
    if _BUS_GRACE_SECONDS > 0:
        await asyncio.sleep(_BUS_GRACE_SECONDS)
    _BUSES.pop(session_id, None)


async def run_session(
    *,
    db: Database,
    settings: Settings,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
    session: Session,
    data_dir: Path,
) -> None:
    bus = _BUSES.get(session.id) or register_bus(session.id)
    stop_reason = ""
    rounds: list[list[RoundContribution]] = []      # rounds[i] = round (i+1) contributions

    try:
        from knights.council.members import assign_member_ids
        from knights.files.builder import prepare_inputs
        from knights.storage.memory import load_memory

        member_map = assign_member_ids(session.enabled_members)
        memory_text = load_memory(data_dir / "memory.md")

        ctx = OrchestratorContext(
            db=db,
            system_prompt=build_system_prompt(
                memory=memory_text,
                template=settings.council.system_prompt_template or None,
            ),
        )

        # session.roles / session.temperatures are already keyed by member_id
        # (m1, m2, ...) — set at form-submit time, so duplicate model entries
        # in `enabled_members` carry distinct roles per slot.
        roles_by_member_id: dict[str, str] = dict(session.roles)
        temperatures_by_member_id: dict[str, float] = dict(session.temperatures)

        # Pick the devil's-advocate member, if requested. Skip when there are
        # fewer than 2 members (DA against nobody is meaningless).
        da_member_id: str | None = None
        if session.devils_advocate and len(member_map) >= 2:
            da_member_id = random.choice(list(member_map.keys()))

        # Build the prepared input ONCE per session and reuse across all rounds.
        # Off the event loop: rendering a big PDF's pages takes seconds of CPU
        # and would otherwise freeze every request and live stream meanwhile.
        prepared = await asyncio.to_thread(
            prepare_inputs, session_id=session.id, db=db, mode=session.normalize_mode,
        )

        # Build providers ONCE per session — reused across all rounds.
        providers: dict[str, Provider] = {
            mid: build_provider(model, secrets, pricing, settings)
            for mid, model in member_map.items()
        }

        # ----- Vision pre-pass -----
        # When the session has any image (standalone uploads or, in normalize
        # mode, PDF page renders), describe each one with a vision-capable
        # model BEFORE round 0 so text-only members can debate the visual
        # content via the description injected into their user prompt.
        from knights.council.vision import (
            collect_vision_images, render_vision_summaries_for_prompt,
            run_vision_prepass, select_vision_model,
        )
        # Off the event loop too: in normalize mode this renders PDF pages.
        vision_images = await asyncio.to_thread(
            collect_vision_images,
            session_id=session.id, db=db, mode=session.normalize_mode,
        )
        vision_context = ""
        if vision_images:
            vision_model = select_vision_model(
                settings=settings,
                council_members=list(member_map.values()),
                explicit_override=session.vision_model_override,
            )
            if vision_model is None:
                log.warning(
                    "Vision pre-pass skipped for session %s: %d image(s) but "
                    "no vision-capable model is configured. Mark a model as "
                    "vision-capable in Settings -> Models or set "
                    "council.vision_model.",
                    session.id, len(vision_images),
                )
            else:
                await bus.push({
                    "event": "vision_started",
                    "data": {
                        "model": vision_model,
                        "image_count": len(vision_images),
                        "sources": [im.source for im in vision_images],
                    },
                })
                vision_provider = build_provider(
                    vision_model, secrets, pricing, settings,
                )

                def _on_image_started(source: str) -> None:
                    bus.publish({
                        "event": "vision_image_started",
                        "data": {"source": source},
                    })

                def _on_image_finished(source: str, summary: str) -> None:
                    bus.publish({
                        "event": "vision_image_finished",
                        "data": {"source": source, "summary": summary},
                    })

                try:
                    summaries = await run_vision_prepass(
                        db=db, session_id=session.id, user_query=session.query,
                        images=vision_images, provider=vision_provider,
                        on_image_started=_on_image_started,
                        on_image_finished=_on_image_finished,
                    )
                    # Re-read from DB so timestamps/ids match what the API
                    # surface will return on /sessions/{id}.
                    persisted = db.list_vision_summaries(session.id)
                    vision_context = render_vision_summaries_for_prompt(persisted)
                    await bus.push({
                        "event": "vision_finished",
                        "data": {
                            "count": len(persisted),
                            "total_cost_usd": sum(s.cost_usd for s in persisted),
                        },
                    })
                except Exception as e:
                    log.warning("Vision pre-pass failed for session %s: %s", session.id, e)
                    await bus.push({
                        "event": "vision_finished",
                        "data": {"count": 0, "total_cost_usd": 0.0, "error": str(e)},
                    })

        # ----- Round 0: first opinions (legacy path, unchanged) -----
        def first_opinion_on_token(mid: str, text: str) -> None:
            bus.publish(
                {"event": "token", "data": {"member_id": mid, "round": 0, "text": text}}
            )

        async def run_first_for(mid: str, model_name: str) -> float:
            op = await run_first_opinion(
                ctx=ctx,
                session=session,
                member_id=mid,
                provider=providers[mid],
                prepared=prepared,
                on_token=first_opinion_on_token,
                role=roles_by_member_id.get(mid),
                temperature=temperatures_by_member_id.get(mid),
                vision_context=vision_context,
            )
            await bus.push({
                "event": "member_finished",
                "data": {
                    "member_id": mid, "round": 0,
                    "tokens_in": op.tokens_in, "tokens_out": op.tokens_out,
                    "cost_usd": op.cost_usd,
                },
            })
            return op.cost_usd

        await bus.push({"event": "round_started", "data": {"round": 0}})
        # Materialize tasks so /stop can cancel them mid-stream.
        round0_tasks = [
            asyncio.create_task(run_first_for(mid, model))
            for mid, model in member_map.items()
        ]
        bus.inflight_tasks.update(round0_tasks)
        try:
            results0 = await asyncio.gather(*round0_tasks, return_exceptions=True)
        finally:
            bus.inflight_tasks.difference_update(round0_tasks)
        # Per-member tolerance: a single provider failure at round 0 used to fail
        # the whole session. Mirror the round-N stub-on-failure behavior — write
        # an empty FirstOpinion so the debate loop has something to read, and
        # keep going. If EVERY member failed, fail the session (no point in a
        # debate with no opinions).
        successful0 = 0
        for mid, result in zip(member_map.keys(), results0):
            if isinstance(result, BaseException):
                # Mark the failure in the persisted content so the chair
                # transcript shows a clear marker rather than empty silence.
                db.save_first_opinion(FirstOpinion(
                    session_id=session.id, member_id=mid,
                    real_model=member_map[mid],
                    content=f"(provider error: {result})",
                    tokens_in=0, tokens_out=0, cost_usd=0.0,
                ))
                await bus.push({
                    "event": "member_finished",
                    "data": {
                        "member_id": mid, "round": 0,
                        "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
                        "error": str(result),
                    },
                })
            else:
                successful0 += 1
        if successful0 == 0:
            errors0 = [r for r in results0 if isinstance(r, BaseException)]
            # If everyone was cancelled, treat it as a user-initiated stop, not a failure.
            if bus.cancel_event.is_set():
                db.set_session_status(session.id, status="cancelled", stop_reason="cancelled", total_cost_usd=db.session_spend(session.id))
                await bus.push({"event": "session_finished", "data": {"reason": "cancelled"}})
                return
            msg = "all members failed: " + "; ".join(str(e) for e in errors0)
            db.set_session_status(session.id, status="failed", stop_reason=msg, total_cost_usd=db.session_spend(session.id))
            await bus.push({"event": "session_failed", "data": {"message": msg}})
            return
        if bus.cancel_event.is_set():
            db.set_session_status(session.id, status="cancelled", stop_reason="cancelled", total_cost_usd=db.session_spend(session.id))
            await bus.push({"event": "session_finished", "data": {"reason": "cancelled"}})
            return
        failed0 = {
            mid for mid, r in zip(member_map.keys(), results0)
            if isinstance(r, BaseException)
        }
        first_opinions = db.list_first_opinions(session.id)
        db.index_session_search(session.id)
        # Enrich the round-0 finished event with the persisted first-opinion
        # content + per-member usage so the SPA can populate the round-zero tabs
        # and per-member cost row without refetching the entire SessionDetail.
        # NOTE: each opinion's full text rides this single event — for a 5-member
        # session with multi-KB opinions that's a 20-50 KB event. Fine for
        # localhost; would be the largest single event in the stream by an
        # order of magnitude if this app ever ran across a slow link.
        first_opinions_payload = [
            {
                "member_id": op.member_id,
                "real_model": op.real_model,
                "content": op.content,
                "tokens_in": op.tokens_in,
                "tokens_out": op.tokens_out,
                "cost_usd": op.cost_usd,
            }
            for op in first_opinions
        ]
        await bus.push({"event": "round_finished", "data": {
            "round": 0, "stop_check": "continue",
            "first_opinions": first_opinions_payload,
        }})
        # Map first_opinion content into the `last_contribs` dict shape used by the debate.
        # confidence=None signals "no prior vote" so the peer context renders
        # "(initial answer)" instead of a misleading "(vote: disagree, confidence 5)".
        last_contribs: dict[str, dict] = {
            mid: {
                "position": "" if mid in failed0 else next(
                    (op.content for op in first_opinions if op.member_id == mid), ""
                ),
                "agree_with_consensus": False,
                "dissent_reason": "",
                "confidence": None,
            }
            for mid in member_map.keys()
        }

        # ----- Debate rounds -----
        # Resolve per-session overrides; fall back to global council settings.
        max_rounds = (
            session.max_rounds_override
            if session.max_rounds_override is not None
            else settings.council.max_rounds
        )
        stagnation_threshold = (
            session.stagnation_threshold_override
            if session.stagnation_threshold_override is not None
            else settings.council.stagnation_threshold
        )
        # Stagnation patience: how many CONSECUTIVE rounds with near-identical
        # positions before declaring "stagnated". 1 = trigger on the first
        # stagnant round (original behavior). Higher = give the debate more
        # chances to break out before stopping.
        stagnation_patience = session.stagnation_patience_override or 1
        prev_positions: dict[str, str] | None = None
        stagnant_count = 0  # consecutive stagnant rounds so far
        member_ids = list(member_map.keys())

        def debate_on_token(mid: str, round_index: int, text: str) -> None:
            bus.publish(
                {"event": "token", "data": {"member_id": mid, "round": round_index, "text": text}}
            )

        async def on_member_finished(mid: str, contrib: RoundContribution) -> None:
            await bus.push({
                "event": "member_finished",
                "data": {
                    "member_id": mid, "round": contrib.round_index,
                    "vote": "agree" if contrib.agree_with_consensus else "disagree",
                    "confidence": contrib.confidence,
                    "tokens_in": contrib.tokens_in,
                    "tokens_out": contrib.tokens_out,
                    "cost_usd": contrib.cost_usd,
                },
            })

        if max_rounds == 0:
            # Backwards-compat / operator knob: skip debate entirely; treat
            # round 0 as a successful end-state ("consensus" by default).
            stop_reason = "consensus"
        else:
            for round_index in range(1, max_rounds + 1):
                if db.get_session_cancelled(session.id):
                    stop_reason = "cancelled"
                    break

                label_map = shuffle_labels(member_ids)
                db.save_label_map(session.id, round_index, label_map)
                # Mark this as the currently in-flight round so the
                # clarification API can target round_index+1 (not the
                # already-running round_index).
                bus.current_round = round_index
                await bus.push({"event": "round_started", "data": {"round": round_index}})

                # Carry-forward semantics: every clarification added before
                # round N starts is visible to round N's prompt. Re-fetched
                # at each round boundary so newly-added ones land naturally.
                round_clarifications = [
                    {"round_index": c.round_index, "text": c.text}
                    for c in db.list_session_clarifications(
                        session.id, up_to_round=round_index,
                    )
                ]

                _round_tasks: list[asyncio.Task] = []

                def _register(tasks: list[asyncio.Task]) -> None:
                    _round_tasks.extend(tasks)
                    bus.inflight_tasks.update(tasks)

                try:
                    contribs_dict = await run_debate_round(
                        ctx=ctx,
                        session=session,
                        round_index=round_index,
                        member_map=member_map,
                        label_map=label_map,
                        last_contribs=last_contribs,
                        providers=providers,
                        on_token=debate_on_token,
                        on_member_finished=on_member_finished,
                        prepared=prepared,
                        roles=roles_by_member_id,
                        temperatures=temperatures_by_member_id,
                        devils_advocate_member_id=da_member_id,
                        clarifications=round_clarifications,
                        vision_context=vision_context,
                        on_tasks_started=_register,
                    )
                finally:
                    bus.inflight_tasks.difference_update(_round_tasks)

                if bus.cancel_event.is_set() or db.get_session_cancelled(session.id):
                    bus.current_round = None
                    stop_reason = "cancelled"
                    break

                round_contribs = list(contribs_dict.values())
                rounds.append(round_contribs)
                db.increment_session_rounds(session.id, round_index)

                if not any(c.position for c in round_contribs):
                    # Every member errored or sent unparseable output. Empty
                    # positions would otherwise compare as "unchanged" and
                    # end the debate as stagnated with a chair call on nothing.
                    bus.current_round = None
                    msg = f"all members failed in round {round_index}"
                    db.set_session_status(session.id, status="failed", stop_reason=msg, total_cost_usd=db.session_spend(session.id))
                    await bus.push({"event": "session_failed", "data": {"message": msg}})
                    return

                # Stop-check member set: exclude the devil's-advocate from BOTH
                # consensus and stagnation. The DA's job is to keep dissenting,
                # so they'd block consensus forever; conversely, a DA whose
                # position stabilizes shouldn't end a debate that's still
                # productively moving among the deliberating members.
                non_da_contribs_dict = {
                    mid: c for mid, c in contribs_dict.items() if mid != da_member_id
                }
                # Voters = members that actually answered. A failed member's
                # stub (empty position, agree=False) must not block consensus
                # forever, but a majority of the council must still be alive.
                voters = {mid: c for mid, c in non_da_contribs_dict.items() if c.position}
                current_positions = {mid: c.position for mid, c in voters.items()}
                from knights.web.app import _compute_round_majority
                # Votes alone aren't consensus: "Rust", "Go", "Rust" all voting
                # agree is still a split. Require one answer across the voters.
                voter_answers = _compute_round_majority(list(voters.values()))
                all_agree = (
                    len(voters) * 2 > len(non_da_contribs_dict)
                    and all(c.agree_with_consensus for c in voters.values())
                    and voter_answers["distinct"] <= 1
                )

                stop_check = "continue"
                # Stagnation accounting: every comparable round either counts
                # toward `stagnant_count` or resets it. Trigger "stagnated"
                # only once we've accumulated `stagnation_patience` in a row.
                if prev_positions is not None and has_stagnated(
                    current_positions, prev_positions,
                    threshold=stagnation_threshold,
                ):
                    stagnant_count += 1
                else:
                    stagnant_count = 0
                if all_agree:
                    stop_reason = "consensus"
                    stop_check = "consensus"
                elif stagnant_count >= stagnation_patience and prev_positions is not None:
                    stop_reason = "stagnated"
                    stop_check = "stagnated"
                elif round_index == max_rounds:
                    stop_reason = "capped"
                    stop_check = "capped"

                # Emit the full round payload so the SPA can append without
                # refetching the entire session. The shape mirrors the
                # SessionDetail.rounds[] entry from /api/v1/sessions/{id}.
                # NOTE: free_text inlines the full provider response per
                # member — for a 5-member 10-round session that's ~10x
                # 20-50 KB events. Fine for localhost; if this app ever
                # ships across a slow link, consider trimming free_text and
                # relying on a refetch for the long form.
                # Compute objective majority for this round so the SPA can
                # surface vote ↔ majority mismatches in real time.
                maj = _compute_round_majority(round_contribs)
                await bus.push({
                    "event": "round_finished",
                    "data": {
                        "round": round_index,
                        "stop_check": stop_check,
                        "label_map": label_map,
                        "majority_position": maj["display"],
                        "majority_count": maj["count"],
                        "majority_total": maj["total"],
                        "majority_clear": maj["clear"],
                        "contributions": [
                            {
                                "member_id": c.member_id,
                                "label": c.label_this_round,
                                "real_model": c.real_model or member_map.get(c.member_id, ""),
                                "position": c.position,
                                "vote": "agree" if c.agree_with_consensus else "disagree",
                                "confidence": c.confidence,
                                "dissent_reason": c.dissent_reason,
                                "citations": c.citations,
                                "pros": c.pros,
                                "cons": c.cons,
                                "free_text": c.full_content,
                                "tokens_in": c.tokens_in,
                                "tokens_out": c.tokens_out,
                                "cost_usd": c.cost_usd,
                                "in_majority": maj["member_in_majority"].get(c.member_id),
                            }
                            for c in sorted(round_contribs, key=lambda c: c.label_this_round)
                        ],
                    },
                })

                # Clear in-flight round before either breaking out or moving
                # to the next iteration so the clarification API knows the
                # runner is between rounds (or done).
                bus.current_round = None

                if stop_check != "continue":
                    break

                # Refresh last_contribs for next round.
                last_contribs = {
                    mid: {
                        "position": c.position,
                        "agree_with_consensus": c.agree_with_consensus,
                        "dissent_reason": c.dissent_reason,
                        "confidence": c.confidence,
                    }
                    for mid, c in contribs_dict.items()
                }
                prev_positions = current_positions

        # ----- Synthesis if not consensus -----
        if stop_reason not in ("consensus", "cancelled"):
            # session.chair_model wins if set (e.g. via rerun, which copies
            # the original session's chair); otherwise fall back to the live
            # settings, then to the first council member as last resort.
            chair_model = session.chair_model or settings.council.chair_model
            if not chair_model:
                chair_model = member_map[member_ids[0]]
                # No chair configured — falling back to the first council member.
                # Models vary in synthesis quality; surface this so the user
                # can pick a deliberate chair in Settings → Council.
                log.warning(
                    "session %s: no chair_model configured; falling back to %s",
                    session.id, chair_model,
                )
            # Use the chair's existing provider if it's a member, else build one.
            chair_provider = None
            for mid, model in member_map.items():
                if model == chair_model:
                    chair_provider = providers[mid]
                    break
            if chair_provider is None:
                # Build a fresh provider for chair (not in council).
                chair_provider = build_provider(chair_model, secrets, pricing, settings)

            def syn_on_token(text: str) -> None:
                bus.publish(
                    {"event": "synthesis_token", "data": {"text": text}}
                )

            # Wrap in a Task so /stop can cancel mid-synthesis. A long-running
            # chair call could otherwise take 30+ s after the user clicked Stop.
            syn_task = asyncio.create_task(synthesize(
                db=db,
                session=session,
                chair_provider=chair_provider,
                first_opinions=first_opinions,
                rounds=rounds,
                member_id_to_real_model={mid: m for mid, m in member_map.items()},
                on_token=syn_on_token,
            ))
            bus.inflight_tasks.add(syn_task)
            try:
                syn = await syn_task
                db.index_session_search(session.id)
            except asyncio.CancelledError:
                # User pressed /stop during synthesis. Set cancel_event
                # defensively — usually a no-op (request_cancel already set
                # it, which is what cancelled this task in the first place),
                # but guards against a CancelledError from somewhere else
                # (e.g. event-loop shutdown) so finalize records cancelled.
                bus.cancel_event.set()
            except Exception as e:
                # Surface the synthesis failure so the user sees why the
                # synthesis section is missing. Don't downgrade the existing
                # stop_reason (capped/stagnated/cancelled stays informative).
                # Push the SSE event FIRST (live UX path) and persist after,
                # so a slow DB write doesn't delay the banner. The persisted
                # column is for "user reopens this session later" — that path
                # tolerates an extra few hundred ms. Trade-off: if the persist
                # write fails, the live banner is still correct, but the
                # post-reload banner is lost (logged at ERROR for visibility).
                msg = str(e)
                await bus.push({
                    "event": "synthesis_failed",
                    "data": {"message": msg, "stop_reason": stop_reason},
                })
                try:
                    db.set_synthesis_error(session.id, msg)
                except Exception as persist_err:
                    log.error(
                        "failed to persist synthesis_error for %s: %s",
                        session.id, persist_err,
                    )
            finally:
                bus.inflight_tasks.discard(syn_task)
            # Cancel during synthesis: override stop_reason so finalize records
            # status='cancelled' rather than the pre-synthesis terminal state.
            if bus.cancel_event.is_set():
                stop_reason = "cancelled"

        # ----- Finalize -----
        # Map stop_reason -> status: consensus|stagnated|capped|cancelled|failed.
        status_map = {
            "consensus": "consensus",
            "stagnated": "stagnated",
            "capped": "capped",
            "cancelled": "cancelled",
        }
        final_status = status_map.get(stop_reason, "failed")

        db.set_session_status(
            session.id, status=final_status,
            stop_reason=stop_reason or "unknown",
            total_cost_usd=db.session_spend(session.id),
        )

        # ----- Auto-suggest memory candidates (best-effort) -----
        # Runs only on terminal states that are NOT cancelled — there's no
        # point spending another chair-LLM call right after the user stopped
        # the session, and the cancel signal is still fresh on the bus.
        if (
            final_status in ("consensus", "stagnated", "capped")
            and not bus.cancel_event.is_set()
        ):
            try:
                from knights.council.memory_suggest import propose_memories
                final_answer = ""
                syn_row = db.get_synthesis(session.id)
                if syn_row is not None:
                    final_answer = syn_row.content
                elif rounds:
                    last = rounds[-1]
                    if last:
                        final_answer = last[0].position
                elif first_opinions:
                    final_answer = first_opinions[0].content

                # Resolve the chair provider, mirroring the synthesis path:
                # if the chair model IS a council member, reuse its provider;
                # otherwise build a fresh provider for the configured chair.
                # The previous fall-back-to-first-member would mis-attribute
                # spend to the wrong model in auxiliary_calls.
                chair_model_name = session.chair_model or settings.council.chair_model
                chair_provider_for_memory = None
                for mid, model in member_map.items():
                    if model == chair_model_name:
                        chair_provider_for_memory = providers[mid]
                        break
                if chair_provider_for_memory is None and chair_model_name:
                    try:
                        chair_provider_for_memory = build_provider(
                            chair_model_name, secrets, pricing, settings,
                        )
                    except Exception as e:
                        log.warning(
                            "memory_suggest: cannot build chair provider %s: %s",
                            chair_model_name, e,
                        )
                if chair_provider_for_memory is None and providers:
                    # Last-ditch fallback: any council member. The
                    # auxiliary_calls row will record THIS member's name as
                    # real_model so the spend attribution is at least honest
                    # about which provider actually charged us.
                    chair_provider_for_memory = next(iter(providers.values()))

                if chair_provider_for_memory is not None and final_answer:
                    # Cancellable: wrap in a Task so /stop terminates the chair
                    # call instead of blocking finalize for 5-10 s.
                    mem_task = asyncio.create_task(propose_memories(
                        query=session.query,
                        final_answer=final_answer,
                        chair_provider=chair_provider_for_memory,
                    ))
                    bus.inflight_tasks.add(mem_task)
                    try:
                        proposal = await mem_task
                    finally:
                        bus.inflight_tasks.discard(mem_task)
                    # Persist the chair call as an auxiliary_calls row so its
                    # cost is visible to the spend rollup (consistent with
                    # first_opinions / round_contributions / synthesis). The
                    # `or "<unknown>"` guards a provider that didn't set name.
                    if proposal.cost_usd > 0 or proposal.tokens_in > 0:
                        try:
                            db.save_auxiliary_call(
                                session_id=session.id,
                                kind="memory_suggest",
                                # `or` only catches falsy strings; getattr
                                # handles a fake provider that didn't set name.
                                real_model=getattr(chair_provider_for_memory, "name", "") or "<unknown>",
                                tokens_in=proposal.tokens_in,
                                tokens_out=proposal.tokens_out,
                                cost_usd=proposal.cost_usd,
                            )
                        except Exception as e:
                            # The chair already charged us — losing the row
                            # leaves session.total_cost_usd > sum(rows). Log
                            # at error level rather than letting the outer
                            # warning catch quietly.
                            log.error(
                                "memory_suggest auxiliary_calls write failed for %s: %s",
                                session.id, e,
                            )
                    db.set_session_status(
                        session.id, status=final_status,
                        stop_reason=stop_reason or "unknown",
                        total_cost_usd=db.session_spend(session.id),
                    )
                    candidates_payload = []
                    for content in proposal.candidates:
                        cid = db.save_memory_candidate(
                            session_id=session.id, content=content,
                        )
                        candidates_payload.append({"id": cid, "content": content})
                    if candidates_payload:
                        await bus.push({
                            "event": "memory_candidates",
                            "data": {"candidates": candidates_payload},
                        })
            except asyncio.CancelledError:
                pass  # /stop fired during memory suggest — bail out cleanly
            except Exception as e:
                log.warning("memory_suggest pipeline failed: %s", e)

        await bus.push({
            "event": "session_finished",
            "data": {"status": final_status, "stop_reason": stop_reason, "total_cost_usd": db.session_spend(session.id)},
        })

    except Exception as e:
        db.set_session_status(session.id, status="failed", stop_reason=str(e), total_cost_usd=db.session_spend(session.id))
        await bus.push({"event": "session_failed", "data": {"message": str(e)}})
    finally:
        bus.close()
        cleanup_task = asyncio.create_task(cleanup_bus_after(session.id))
        track_task(cleanup_task)

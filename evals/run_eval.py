"""Council-vs-solo accuracy eval.

Answers the question every multi-agent README dodges: is the council actually
more accurate than its individual members?

For each question in questions.json the harness runs, through the real HTTP
API of a running Knights server:

  - one *solo* session per member (max_rounds=0 → just the first opinion), and
  - one *council* session with all members debating (bounded rounds).

Each run is graded against the question's `accept` regexes. Results are
checkpointed to a JSONL file as they complete, so an interrupted eval resumes
where it left off instead of re-spending tokens.

Usage (server must be running, members enabled in Settings):

    python evals/run_eval.py --members qwen3:8b,llama3.1:8b,deepseek-r1:8b
    python evals/run_eval.py --members ... --chair qwen3:8b --max-rounds 3
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

POLL_INTERVAL_S = 3.0
FINAL_ANSWER_RE = re.compile(r"FINAL ANSWER:\s*(.+)", re.IGNORECASE)
TERMINAL_STATUSES = {"consensus", "stagnated", "capped", "failed", "cancelled"}


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    accept: list[str]

    @property
    def prompt(self) -> str:
        return (
            f"{self.question}\n\n"
            "Reason as needed, then end your reply with a single line in exactly "
            "this form:\nFINAL ANSWER: <your short answer>"
        )


@dataclass(frozen=True)
class RunResult:
    question_id: str
    condition: str  # "solo:<model>" or "council"
    session_id: str
    status: str
    answer_text: str
    correct: bool
    cost_usd: float


class EvalError(Exception):
    """A run could not be completed or graded."""


def load_questions(path: Path) -> list[Question]:
    raw = json.loads(path.read_text())
    return [Question(**item) for item in raw]


def grade(text: str, accept: list[str]) -> bool:
    """Grade the FINAL ANSWER line if present, else the whole text."""
    target = text
    matches = FINAL_ANSWER_RE.findall(text)
    if matches:
        target = matches[-1]
    return any(re.search(pat, target, re.IGNORECASE) for pat in accept)


async def start_session(
    client: httpx.AsyncClient,
    *,
    prompt: str,
    members: list[str],
    max_rounds: int,
    chair: str,
) -> str:
    data: dict[str, str | list[str]] = {
        "query": prompt,
        "member": members,  # repeated form field, one per member
        "max_rounds_override": str(max_rounds),
        "chair_model_override": chair,
    }
    # Stale keep-alive connections surface as transient ReadErrors when the
    # backend stalls on a model swap; retry with backoff before giving up.
    last_exc: httpx.TransportError | None = None
    for attempt in range(3):
        try:
            resp = await client.post("/api/v1/council/run", data=data)
        except httpx.TransportError as exc:
            last_exc = exc
            await asyncio.sleep(2.0 * (attempt + 1))
            continue
        if resp.status_code != 200:
            raise EvalError(f"council/run returned {resp.status_code}: {resp.text[:300]}")
        return str(resp.json()["session_id"])
    raise EvalError(f"council/run failed after retries: {last_exc!r}")


async def wait_for_session(
    client: httpx.AsyncClient, session_id: str, *, timeout_s: float
) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout_s
    while True:
        try:
            resp = await client.get(f"/api/v1/sessions/{session_id}")
            resp.raise_for_status()
        except httpx.TransportError:
            # Transient drop while polling — the session keeps running
            # server-side, so just poll again.
            await asyncio.sleep(POLL_INTERVAL_S)
            continue
        detail: dict = resp.json()
        if detail["session"]["status"] in TERMINAL_STATUSES:
            return detail
        if asyncio.get_event_loop().time() > deadline:
            raise EvalError(f"session {session_id} timed out after {timeout_s}s")
        await asyncio.sleep(POLL_INTERVAL_S)


def extract_solo_answer(detail: dict) -> str:
    opinions = detail["first_opinions"]
    if not opinions:
        raise EvalError("solo session produced no first opinion")
    return str(opinions[0]["content"])


def extract_council_answer(detail: dict) -> str:
    """The council's final answer: synthesis if a chair ran, else the final
    round's majority position plus the agreeing members' full texts."""
    synthesis = detail.get("synthesis")
    if synthesis and synthesis.get("content"):
        return str(synthesis["content"])
    rounds = detail.get("rounds") or []
    if rounds:
        last = rounds[-1]
        contribs = last["contributions"]
        # Prefer the members whose final vote was "agree" (on consensus that is
        # everyone); fall back to the server-computed majority cluster, then to
        # all contributions. The clustering can return no clear majority even
        # on unanimous agreement, so it can't be the primary signal.
        chosen = [c for c in contribs if c.get("vote") == "agree"]
        if not chosen:
            chosen = [c for c in contribs if c.get("in_majority")] or contribs
        parts = [str(last.get("majority_position") or "")]
        parts.extend(
            f"{c.get('position') or ''}\n{c.get('free_text') or ''}" for c in chosen
        )
        return "\n".join(p for p in parts if p.strip())
    # 0-round council (shouldn't happen with max_rounds >= 1): fall back to
    # the concatenated first opinions.
    return "\n".join(str(o["content"]) for o in detail["first_opinions"])


async def run_one(
    client: httpx.AsyncClient,
    q: Question,
    *,
    condition: str,
    members: list[str],
    max_rounds: int,
    chair: str,
    timeout_s: float,
) -> RunResult:
    session_id = await start_session(
        client, prompt=q.prompt, members=members, max_rounds=max_rounds, chair=chair
    )
    detail = await wait_for_session(client, session_id, timeout_s=timeout_s)
    status = str(detail["session"]["status"])
    if status in ("failed", "cancelled"):
        raise EvalError(f"session {session_id} ended {status}")
    text = (
        extract_solo_answer(detail)
        if condition.startswith("solo:")
        else extract_council_answer(detail)
    )
    return RunResult(
        question_id=q.id,
        condition=condition,
        session_id=session_id,
        status=str(detail["session"]["stop_reason"] or status),
        answer_text=text,
        correct=grade(text, q.accept),
        cost_usd=float(detail["session"]["total_cost_usd"]),
    )


def load_checkpoint(path: Path) -> dict[tuple[str, str], dict]:
    done: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            done[(row["question_id"], row["condition"])] = row
    return done


def append_checkpoint(path: Path, result: RunResult) -> None:
    row = {
        "question_id": result.question_id,
        "condition": result.condition,
        "session_id": result.session_id,
        "status": result.status,
        "correct": result.correct,
        "cost_usd": result.cost_usd,
        "answer_excerpt": result.answer_text[-400:],
    }
    with path.open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def summarize(done: dict[tuple[str, str], dict], questions: list[Question]) -> str:
    qids = [q.id for q in questions]
    conditions = sorted({cond for (_, cond) in done})
    # Council last so the table reads baseline → council.
    conditions.sort(key=lambda c: (c == "council", c))
    lines = ["", f"{'condition':<28} {'correct':>7} {'of':>4} {'accuracy':>9}"]
    lines.append("-" * 52)
    for cond in conditions:
        rows = [done[(qid, cond)] for qid in qids if (qid, cond) in done]
        if not rows:
            continue
        n_correct = sum(1 for r in rows if r["correct"])
        lines.append(
            f"{cond:<28} {n_correct:>7} {len(rows):>4} {n_correct / len(rows):>8.0%}"
        )
    total_cost = sum(r["cost_usd"] for r in done.values())
    lines.append(f"\nTotal API cost: ${total_cost:.4f}")
    return "\n".join(lines)


async def verify_members(client: httpx.AsyncClient, members: list[str], chair: str) -> None:
    resp = await client.get("/api/v1/models")
    resp.raise_for_status()
    enabled = {m["name"] for m in resp.json()["models"] if m.get("enabled", True)}
    missing = [m for m in [*members, chair] if m not in enabled]
    if missing:
        raise EvalError(
            f"Models not enabled on the server: {missing}. "
            "Enable them in Settings → Models first."
        )


async def main_async(args: argparse.Namespace) -> int:
    questions = load_questions(Path(args.questions))[: args.limit or None]
    members = [m.strip() for m in args.members.split(",") if m.strip()]
    if len(members) < 2:
        print("Need at least 2 members for a council.", file=sys.stderr)
        return 2
    chair = args.chair or members[0]
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = load_checkpoint(out_path)
    if done:
        print(f"Resuming: {len(done)} runs already in {out_path}")

    timeout = httpx.Timeout(30.0, read=120.0)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=timeout) as client:
        await verify_members(client, members, chair)
        plan: list[tuple[Question, str, list[str], int]] = []
        for q in questions:
            for m in members:
                plan.append((q, f"solo:{m}", [m], 0))
            plan.append((q, "council", members, args.max_rounds))

        # Sequential on purpose: local Ollama serializes anyway, and one
        # council at a time keeps per-run wall-clock predictable.
        for q, condition, run_members, max_rounds in plan:
            if (q.id, condition) in done:
                continue
            label = f"[{q.id}] {condition}"
            print(f"{label} ...", flush=True)
            try:
                result = await run_one(
                    client, q,
                    condition=condition, members=run_members,
                    max_rounds=max_rounds, chair=chair,
                    timeout_s=args.run_timeout,
                )
            except EvalError as exc:
                print(f"{label} ERROR: {exc}", file=sys.stderr)
                continue
            append_checkpoint(out_path, result)
            done[(q.id, condition)] = {
                "question_id": q.id, "condition": condition,
                "session_id": result.session_id, "status": result.status,
                "correct": result.correct, "cost_usd": result.cost_usd,
            }
            print(f"{label} -> {'✓ correct' if result.correct else '✗ wrong'} ({result.status})")

    print(summarize(done, questions))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:7777")
    parser.add_argument("--members", required=True,
                        help="Comma-separated model names (as enabled in Settings)")
    parser.add_argument("--chair", default="",
                        help="Chair model for synthesis (default: first member)")
    parser.add_argument("--max-rounds", type=int, default=3,
                        help="Debate round cap for council runs (default 3)")
    parser.add_argument("--questions", default=str(Path(__file__).parent / "questions.json"))
    parser.add_argument("--out", default=str(Path(__file__).parent / "results.jsonl"))
    parser.add_argument("--limit", type=int, default=0,
                        help="Only run the first N questions (0 = all)")
    parser.add_argument("--run-timeout", type=float, default=3600.0,
                        help="Per-session timeout in seconds (default 60 min — local "
                             "reasoning models can take ~6 min per debate contribution)")
    raise SystemExit(asyncio.run(main_async(parser.parse_args())))


if __name__ == "__main__":
    main()

from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
import mimetypes
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from knights.council.members import assign_member_ids
from knights.files.sanitize import sanitize_filename
from knights.storage.db import Database, Session, SessionFile
from knights.storage.memory import load_memory, save_memory
from knights.storage.settings import Settings
from knights.storage.pricing import ModelPrice
from knights.pricing_sync import (
    LOCAL_PROVIDERS, STATUS_FILE, PriceFetcher, PriceUpdater, fetch_price_list, load_status,
    is_placeholder, unknown_models, unlisted_models, utc_now,
)
from knights.web import runner
from knights.web.deps import AppState
from knights.web.sse import sse_stream


# Allow letters/digits/dots/underscores/dashes plus `:` and `/` for Ollama
# tags (`qwen3:8b`) and OpenRouter `vendor/model[:tag]` ids
# (`deepseek/deepseek-chat-v3.1:free`).
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _hostname(value: str) -> str | None:
    """Hostname from an Origin ("http://[::1]:5173") or Host ("127.0.0.1:7777")."""
    return urlsplit(value if "://" in value else "//" + value).hostname

# --------------------------------------------------------------------------
# Objective-majority computation per round.
#
# The runner's `agree_with_consensus` field is the model's SUBJECTIVE vote
# on whether the council is converging — each model decides what "consensus"
# means in its head. Two models can hold the same answer yet vote
# differently. We compute an OBJECTIVE majority server-side by clustering
# round contributions by their first content-bearing noun (the "answer"
# token like Rust / Framework / Postgres). This mirrors the frontend's
# changedFrom heuristic so the user-facing "changed" and "in majority"
# signals stay aligned.
# --------------------------------------------------------------------------

_STOPSTART = frozenset({
    "i", "id", "ive", "im", "we", "after", "before", "when", "while", "the",
    "a", "an", "both", "either", "this", "that", "these", "those", "my",
    "our", "your", "their", "his", "her", "its", "it", "is", "are", "was",
    "were", "be", "been", "being", "have", "has", "had", "do", "does", "did",
    "will", "would", "should", "could", "may", "might", "must", "shall",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "as", "or",
    "and", "but", "so", "if", "because", "although", "though", "since",
    "considering", "given", "overall", "first", "second", "third", "finally",
    "position", "reasoning", "answer", "choice", "option", "best",
})
_ANSWER_NOUN_RE = re.compile(r"[A-Z][A-Za-z0-9.+_-]{1,40}")
_POSITION_PREFIX_RE = re.compile(r"^\s*position:\s*", re.IGNORECASE)


def _first_answer_noun(text: str | None) -> str | None:
    """Pull the first content-bearing capitalized noun from a position string.
    Skips sentence-starter pronouns / articles / connectives so "I would
    argue that Rust..." yields "rust", not "i". Lowercased return."""
    if not text:
        return None
    text = _POSITION_PREFIX_RE.sub("", text)
    for m in _ANSWER_NOUN_RE.finditer(text):
        token = m.group()
        if token.lower() not in _STOPSTART:
            return token.lower()
    return None


def _compute_round_majority(contributions: list) -> dict:
    """Cluster a round's contributions by first-answer noun, return the
    majority noun + count + clear-majority flag + per-member membership.

    Empty/missing position strings (e.g. stub contributions for members that
    errored) are dropped from the count. `member_in_majority` is None when
    membership is unknown (no clear majority, or no answer noun found), so
    the SPA shows no vote-vs-majority badge on a guess. `distinct` counts the
    different answer nouns, for the runner's consensus check."""
    nouns: dict[str, str | None] = {
        c.member_id: _first_answer_noun(c.position) for c in contributions
    }
    counts: dict[str, int] = {}
    for noun in nouns.values():
        if noun:
            counts[noun] = counts.get(noun, 0) + 1
    if not counts:
        return {
            "noun": None,
            "count": 0,
            "total": len(contributions),
            "clear": False,
            "member_in_majority": {mid: None for mid in nouns},
            "display": None,
            "distinct": 0,
        }
    best_noun = max(counts, key=lambda k: counts[k])
    best_count = counts[best_noun]
    total = len(contributions)
    # A "clear" majority requires strict majority — more than half. Tied
    # pluralities (e.g. 2/4) are not clear.
    clear = best_count * 2 > total
    # A user-friendly display position: the actual position string of any
    # member that landed on the majority noun (rather than the bare noun).
    display = next(
        (c.position for c in contributions
         if nouns.get(c.member_id) == best_noun and c.position),
        best_noun,
    )
    return {
        "noun": best_noun,
        "count": best_count,
        "total": total,
        "clear": clear,
        "member_in_majority": {
            mid: (noun == best_noun) if clear and noun else None
            for mid, noun in nouns.items()
        },
        "display": display,
        "distinct": len(counts),
    }
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_SESSION_BYTES = 400 * 1024 * 1024
_VALID_ROLES = {"default", "skeptic", "advocate", "domain-expert"}

# Provider-family ↔ secrets-env-var mapping for families that authenticate
# with an API key. Keyless families (e.g. ollama, which is a local daemon)
# are NOT here but are still valid providers — keep them in _VALID_PROVIDERS.
# When adding a new keyed provider, register the factory in
# knights/providers/__init__.py AND add an entry here.
_FAMILY_ENV_VAR: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GEMINI_API_KEY",
    "xai": "XAI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
_KEYLESS_PROVIDERS: frozenset[str] = frozenset({"ollama"})
_VALID_PROVIDERS: set[str] = set(_FAMILY_ENV_VAR.keys()) | set(_KEYLESS_PROVIDERS)
_API_KEY_NAMES: tuple[str, ...] = tuple(_FAMILY_ENV_VAR.values())


def _has_key(provider: str, secrets: dict[str, str]) -> bool:
    """Whether a model's provider can authenticate. Keyless providers (local
    daemons) always count; this does not check that the daemon is running."""
    return provider in _KEYLESS_PROVIDERS or bool(secrets.get(_FAMILY_ENV_VAR.get(provider, ""), ""))


def _parse_member_roles_temps(
    form, member: list[str]
) -> tuple[dict[str, str], dict[str, float]]:
    """Parse roles + temperatures from a council-run form into
    member_id-keyed dicts (m1, m2, ...).

    Supports two encodings:

    1. **Parallel arrays** (new — supports duplicate models):
       form contains multiple `role` and `temp` values aligned with `member`.
       e.g. member=alpha&member=alpha&role=skeptic&role=advocate&temp=&temp=1.2

    2. **Per-name legacy** (old — for back-compat with existing tests):
       form contains `role_for_<modelname>` and `temp_for_<modelname>` per model.

    Detection: if the parallel `role` list has at least len(member) entries,
    use the parallel encoding; otherwise fall back to per-name lookup.
    Raises HTTPException(400) on validation failures.
    """
    role_list = form.getlist("role") if hasattr(form, "getlist") else []
    temp_list = form.getlist("temp") if hasattr(form, "getlist") else []

    use_parallel = len(role_list) >= len(member)

    roles: dict[str, str] = {}
    temps: dict[str, float] = {}
    for idx, name in enumerate(member):
        member_id = f"m{idx + 1}"
        if use_parallel:
            role = role_list[idx] if idx < len(role_list) else "default"
            temp_raw = temp_list[idx] if idx < len(temp_list) else ""
        else:
            role = form.get(f"role_for_{name}", "default")
            temp_raw = form.get(f"temp_for_{name}", "")
        if not isinstance(role, str):
            role = "default"
        if role not in _VALID_ROLES:
            raise HTTPException(400, f"Unknown role: {role}")
        if role != "default":
            roles[member_id] = role
        temp_str = temp_raw.strip() if isinstance(temp_raw, str) else ""
        if temp_str:
            try:
                temp = float(temp_str)
            except ValueError:
                raise HTTPException(400, f"Invalid temperature: {temp_str!r}")
            if not (0.0 <= temp <= 2.0):
                raise HTTPException(400, "temperature must be 0.0..2.0")
            temps[member_id] = temp
    return roles, temps


def _mask_key(value: str) -> str:
    """Render an API key for display without revealing it. Requires at least
    16 chars before showing prefix+suffix; otherwise fully masks. The 16-char
    floor ensures `[:7]` and `[-4:]` never overlap with at least 5 hidden chars
    in the middle."""
    if not value:
        return "(not set)"
    if len(value) < 16:
        return "***"
    return value[:7] + "***" + value[-4:]


def _local_period_starts_utc(now_local=None) -> tuple[str, str]:
    """Return (day_start_utc_iso, month_start_utc_iso) for "today" and "this
    month" in the host's local timezone, formatted as UTC ISO so they can be
    string-compared against the UTC ISO timestamps stored in `created_at`.

    Why this care: rows are persisted as `datetime.now(timezone.utc).isoformat()`
    (always UTC offset +00:00). If we built `day_start` in local-tz ISO form
    we'd be comparing strings with different offsets, which sorts
    lexicographically — not as moments in time. Taking the local-midnight as
    a tz-aware datetime and converting to UTC fixes this.

    Caveat: the boundary is captured at call time using the host's then-current
    tz. If the system tz changes mid-session (DST transition, manual change),
    the next call computes a new boundary. For a one-user local app this is
    acceptable — at worst, a session straddling a DST jump sees its budget
    window shift by an hour.

    `now_local` is injectable for tests (must be tz-aware); production passes
    None and gets `datetime.now().astimezone()`.
    """
    from datetime import datetime, timezone
    if now_local is None:
        now_local = datetime.now().astimezone()
    day_start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start_local = day_start_local.replace(day=1)
    return (
        day_start_local.astimezone(timezone.utc).isoformat(),
        month_start_local.astimezone(timezone.utc).isoformat(),
    )


def _check_spend_caps(live) -> None:
    """Raise HTTPException(402) if today's or this month's accumulated spend
    has hit the configured daily/monthly cap. Both caps default to 0 (off).

    "Today" and "this month" are local-tz boundaries (a local app user expects
    midnight rollover at their midnight, not UTC's), but the SQL comparison
    happens against UTC ISO strings — see _local_period_starts_utc.
    """
    council = live.settings.council
    if council.daily_budget_usd <= 0 and council.monthly_budget_usd <= 0:
        return
    day_start, month_start = _local_period_starts_utc()
    if council.daily_budget_usd > 0:
        spent = live.db.spend_since(day_start)
        if spent >= council.daily_budget_usd:
            raise HTTPException(
                402,
                f"Daily spend cap (${council.daily_budget_usd:.2f}) reached: "
                f"${spent:.4f} spent today (resets at local midnight).",
            )
    if council.monthly_budget_usd > 0:
        spent = live.db.spend_since(month_start)
        if spent >= council.monthly_budget_usd:
            raise HTTPException(
                402,
                f"Monthly spend cap (${council.monthly_budget_usd:.2f}) reached: "
                f"${spent:.4f} spent this month.",
            )


def build_app(
    *,
    db: Database,
    settings: Settings,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
    data_dir: Path | None = None,
    allowed_hosts: frozenset[str] | None = None,
    price_fetcher: PriceFetcher | None = None,
    price_sync: bool = False,
) -> FastAPI:
    """allowed_hosts: hostnames the Host header may carry (main.py passes the
    loopback names). None skips the Host check, e.g. for TestClient's
    "testserver"; cross-site writes are refused either way.

    price_sync: keep prices current in the background (main.py turns it on).
    Off by default so tests never touch the network; the "Update now"
    endpoint works either way, using price_fetcher when given."""
    updater = PriceUpdater(price_fetcher or fetch_price_list)
    background: set[asyncio.Task] = set()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # The loop itself checks the auto-update switch, so switching it on
        # later works without a restart.
        task = asyncio.create_task(updater.run_forever(app.state.knights)) if price_sync else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    def schedule_price_refresh(live: AppState) -> None:
        """Fire-and-forget refresh after a change that needs a price."""
        if price_sync and live.settings.pricing.auto_update:
            t = asyncio.create_task(updater.refresh(live))
            background.add(t)
            t.add_done_callback(background.discard)

    def pricing_status(live: AppState) -> dict:
        st = load_status(live.data_dir / STATUS_FILE)
        return {
            "auto_update": live.settings.pricing.auto_update,
            "last_success_at": st.last_success_at,
            "last_error": st.last_error,
            "unknown_models": unknown_models(live.pricing, live.settings.models),
            "unlisted_models": unlisted_models(live.pricing, live.settings.models, st.last_success_at),
        }

    app = FastAPI(title="Knights of the Round Table", lifespan=lifespan)
    app.state.price_updater = updater
    origin_hosts = allowed_hosts or LOOPBACK_HOSTS

    # There is no auth (single-user localhost), so refuse what a browser
    # sends on another site's behalf: cross-site writes (they'd spend your
    # API credit or change keys) and requests whose Host is a foreign domain
    # rebound to 127.0.0.1 (DNS rebinding, which would let it read replies).
    @app.middleware("http")
    async def _same_origin_only(request: Request, call_next):
        if allowed_hosts is not None and _hostname(request.headers.get("host", "")) not in allowed_hosts:
            return PlainTextResponse("Invalid Host header", status_code=400)
        origin = request.headers.get("origin")
        if (
            request.method not in _SAFE_METHODS
            and origin is not None
            and _hostname(origin) not in origin_hosts
        ):
            return PlainTextResponse("Cross-site request refused", status_code=403)
        return await call_next(request)
    state = AppState(
        db=db,
        settings=settings,
        secrets=secrets,
        pricing=pricing,
        data_dir=data_dir or Path("data"),
    )
    app.state.knights = state

    # Mount the built Vue SPA under /app/ if the build output exists.
    # `npm run build` in frontend/ produces frontend/dist/.
    spa_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if spa_dist.exists():
        # Serve the build's hashed asset files at /app/assets/...
        app.mount("/app/assets", StaticFiles(directory=str(spa_dist / "assets")), name="spa-assets")
        # Catch-all fallback: any /app/<anything> route serves the SPA's index.html
        # so Vue Router can take over client-side. Must be registered AFTER the
        # other /api/* routes so they win, but BEFORE the legacy `/` route.
        _spa_index = spa_dist / "index.html"

        @app.get("/app", response_class=HTMLResponse, include_in_schema=False)
        @app.get("/app/{spa_path:path}", response_class=HTMLResponse, include_in_schema=False)
        def spa_fallback(spa_path: str = "") -> HTMLResponse:
            if not _spa_index.exists():
                raise HTTPException(404, "SPA not built. Run `npm run build` in frontend/.")
            return HTMLResponse(_spa_index.read_text())

    # ---- JSON API used by the Vue SPA ----

    @app.get("/api/v1/models")
    def api_models(request: Request) -> dict:
        live = request.app.state.knights
        models = [
            {
                "name": m.name,
                "provider": m.provider,
                "enabled": m.enabled,
                "default_in_council": m.default_in_council,
                "supports_vision": m.supports_vision,
                "has_key": _has_key(m.provider, live.secrets),
            }
            for m in live.settings.models.values() if m.enabled
        ]
        return {"models": models}

    @app.get("/api/v1/sessions")
    def api_sessions(request: Request, q: str = "") -> dict:
        live = request.app.state.knights
        if q.strip():
            sessions = live.db.search_sessions(q, limit=50)
        else:
            sessions = live.db.list_recent_sessions(limit=20)
        return {
            "sessions": [
                {
                    "id": s.id,
                    "title": s.title,
                    "query": s.query,
                    "status": s.status,
                    "created_at": s.created_at,
                    "total_cost_usd": s.total_cost_usd,
                }
                for s in sessions
            ],
            "query": q,
        }

    @app.post("/api/v1/council/run")
    async def api_run_council(
        request: Request,
        query: str = Form(...),
        member: list[str] = Form(...),
        normalize_mode: str = Form("normalize"),
        devils_advocate: str = Form(""),
        # Per-session overrides. Empty string = use global setting.
        max_rounds_override: str = Form(""),
        stagnation_threshold_override: str = Form(""),
        stagnation_patience_override: str = Form(""),
        chair_model_override: str = Form(""),
        vision_model_override: str = Form(""),
        files: list[UploadFile] = File(default_factory=list),
    ) -> dict:
        # Reuse the same body as run_council (without redirect): build session,
        # persist files, schedule task, return {session_id}.
        if not member:
            raise HTTPException(400, "Pick at least one member")
        if normalize_mode not in ("normalize", "native"):
            raise HTTPException(400, "normalize_mode must be 'normalize' or 'native'")
        live = request.app.state.knights

        _check_spend_caps(live)

        form = await request.form()
        roles_dict, temperatures_dict = _parse_member_roles_temps(form, member)

        # Parse + validate optional overrides BEFORE reading uploads or
        # creating the session row, so a bad override fails fast and cleanly.
        def _opt_int(raw: str, name: str) -> int | None:
            v = (raw or "").strip()
            if not v: return None
            try: return int(v)
            except ValueError:
                raise HTTPException(400, f"{name} must be an integer")
        def _opt_float(raw: str, name: str) -> float | None:
            v = (raw or "").strip()
            if not v: return None
            try: return float(v)
            except ValueError:
                raise HTTPException(400, f"{name} must be a number")

        max_rounds_o = _opt_int(max_rounds_override, "max_rounds_override")
        stag_thresh_o = _opt_float(stagnation_threshold_override, "stagnation_threshold_override")
        stag_patience_o = _opt_int(stagnation_patience_override, "stagnation_patience_override")
        chair_o = (chair_model_override or "").strip()

        # Bounds checks.
        if max_rounds_o is not None and max_rounds_o < 0:
            raise HTTPException(400, "max_rounds_override must be >= 0")
        if stag_thresh_o is not None and not (0.5 <= stag_thresh_o <= 1.0):
            raise HTTPException(400, "stagnation_threshold_override must be in 0.5..1.0")
        if stag_patience_o is not None and stag_patience_o < 1:
            raise HTTPException(400, "stagnation_patience_override must be >= 1")
        # Resolve effective max_rounds for the patience-vs-max check.
        effective_max = (
            max_rounds_o
            if max_rounds_o is not None
            else live.settings.council.max_rounds
        )
        if (
            stag_patience_o is not None
            and effective_max > 0
            and stag_patience_o >= effective_max
        ):
            raise HTTPException(
                400,
                f"stagnation_patience_override ({stag_patience_o}) must be less than "
                f"max_rounds ({effective_max}) — otherwise stagnation never triggers",
            )
        if chair_o and chair_o not in live.settings.models:
            raise HTTPException(400, f"chair_model_override: unknown model {chair_o!r}")
        vision_o = (vision_model_override or "").strip()
        if vision_o:
            vcfg = live.settings.models.get(vision_o)
            if vcfg is None:
                raise HTTPException(400, f"vision_model_override: unknown model {vision_o!r}")
            if not vcfg.supports_vision:
                raise HTTPException(
                    400,
                    f"vision_model_override {vision_o!r} must have supports_vision=true "
                    f"(enable it in Settings → Models first).",
                )

        # Stream each upload to a staging dir on disk in 1 MB chunks, so a
        # 400 MB session never sits in RAM and an oversized file aborts early.
        # The dir is renamed into place once the session row exists.
        uploads_root = live.data_dir / "uploads"
        uploads_root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=uploads_root))
        valid_files: list[tuple[str, str, int]] = []  # (stored name, original, bytes)
        used_names: set[str] = set()  # lowercased: macOS file names ignore case
        total_bytes = 0
        CHUNK = 1024 * 1024
        try:
            for upload in files:
                if not upload.filename:
                    continue
                name = sanitize_filename(upload.filename)
                unique = name
                i = 2
                while unique.lower() in used_names:
                    if "." in name:
                        head, _, tail = name.rpartition(".")
                        unique = f"{head}-{i}.{tail}"
                    else:
                        unique = f"{name}-{i}"
                    i += 1
                size = 0
                with open(staging / unique, "wb") as out:
                    while chunk := await upload.read(CHUNK):
                        size += len(chunk)
                        if size > MAX_FILE_BYTES:
                            raise HTTPException(400, f"File {upload.filename!r} exceeds 100 MB")
                        if total_bytes + size > MAX_SESSION_BYTES:
                            raise HTTPException(400, "Total upload exceeds 400 MB")
                        await asyncio.to_thread(out.write, chunk)
                if size == 0:
                    (staging / unique).unlink()
                    continue
                used_names.add(unique.lower())
                total_bytes += size
                valid_files.append((unique, upload.filename, size))

            session = Session.new(query=query, enabled_members=member)
            session.normalize_mode = normalize_mode
            session.devils_advocate = bool(devils_advocate)
            session.roles = roles_dict
            session.temperatures = temperatures_dict
            # Snapshot the chair at session-create time. Override wins over the
            # global setting if provided.
            session.chair_model = chair_o or live.settings.council.chair_model
            session.max_rounds_override = max_rounds_o
            session.stagnation_threshold_override = stag_thresh_o
            session.stagnation_patience_override = stag_patience_o
            session.vision_model_override = vision_o
            live.db.create_session(session)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

        uploads_dir = uploads_root / session.id
        if valid_files:
            staging.rename(uploads_dir)
        else:
            staging.rmdir()
        for unique_name, original, size in valid_files:
            mime, _ = mimetypes.guess_type(unique_name)
            live.db.save_session_file(SessionFile(
                session_id=session.id,
                filename=unique_name,
                original_name=original,
                mime=mime or "application/octet-stream",
                size_bytes=size,
                path=str(uploads_dir / unique_name),
            ))

        runner.register_bus(session.id)
        task = asyncio.create_task(runner.run_session(
            db=live.db, settings=live.settings, secrets=live.secrets,
            pricing=live.pricing, session=session, data_dir=live.data_dir,
        ))
        runner.track_task(task)
        return {"session_id": session.id}

    # ---- v1 JSON Settings API ----

    @app.get("/api/v1/settings")
    def api_settings(request: Request) -> dict:
        live = request.app.state.knights
        from knights.storage.memory import load_memory
        models = [
            {
                "name": m.name,
                "provider": m.provider,
                "enabled": m.enabled,
                "default_in_council": m.default_in_council,
                "supports_vision": m.supports_vision,
            }
            for m in live.settings.models.values()
        ]
        masked_secrets = {
            k: _mask_key(live.secrets.get(k, ""))
            for k in _API_KEY_NAMES
        }
        c = live.settings.council
        council = {
            "max_rounds": c.max_rounds,
            "stagnation_threshold": c.stagnation_threshold,
            "chair_model": c.chair_model,
            "vision_model": c.vision_model,
            "default_normalize_mode": c.default_normalize_mode,
            "system_prompt_template": c.system_prompt_template,
            "daily_budget_usd": c.daily_budget_usd,
            "monthly_budget_usd": c.monthly_budget_usd,
        }
        pricing_rows = []
        for name, cfg in live.settings.models.items():
            p = live.pricing.get(name)
            if p is None and cfg.provider in LOCAL_PROVIDERS:
                p = ModelPrice(0.0, 0.0, "local", None)  # free before any fetch records it
            elif p is not None and is_placeholder(p):
                p = None  # an old $0/$0 filler is not a price
            pricing_rows.append({
                "name": name,
                "input_per_mtok": p.input_per_mtok if p else 0.0,
                "output_per_mtok": p.output_per_mtok if p else 0.0,
                "source": p.source if p else None,
                "updated_at": p.updated_at if p else None,
                "known": p is not None,
            })
        memory_text = load_memory(live.data_dir / "memory.md")
        pending_candidates = [
            {"id": mc.id, "session_id": mc.session_id, "content": mc.content,
             "created_at": mc.created_at}
            for mc in live.db.list_memory_candidates(status="pending")
        ]
        return {
            "models": models,
            "secrets_masked": masked_secrets,
            "council": council,
            "pricing_rows": pricing_rows,
            "pricing_status": pricing_status(live),
            "memory_text": memory_text,
            "pending_candidates": pending_candidates,
        }

    @app.post("/api/v1/settings/models/{name:path}/toggle")
    def api_toggle_model(name: str, request: Request) -> dict:
        from dataclasses import replace as _replace
        live = request.app.state.knights
        cfg = live.settings.models.get(name)
        if cfg is None:
            raise HTTPException(404)
        new_models = dict(live.settings.models)
        new_models[name] = _replace(cfg, enabled=not cfg.enabled)
        live.replace_settings(replace(live.settings, models=new_models), persist=True)
        return {"ok": True, "enabled": not cfg.enabled}

    @app.post("/api/v1/settings/models/{name:path}/toggle-vision")
    def api_toggle_vision(name: str, request: Request) -> dict:
        """Flip the per-model vision flag. Lets the user mark a specific
        Ollama model (e.g. `llama3.2-vision:11b`) as vision-capable without
        affecting other models that share the same provider family."""
        from dataclasses import replace as _replace
        live = request.app.state.knights
        cfg = live.settings.models.get(name)
        if cfg is None:
            raise HTTPException(404)
        new_models = dict(live.settings.models)
        new_models[name] = _replace(cfg, supports_vision=not cfg.supports_vision)
        live.replace_settings(replace(live.settings, models=new_models), persist=True)
        return {"ok": True, "supports_vision": not cfg.supports_vision}

    @app.post("/api/v1/settings/models")
    async def api_add_model(request: Request) -> dict:
        from knights.storage.settings import ModelConfig, provider_vision_default
        body = await request.json()
        name = (body.get("name") or "").strip()
        provider = body.get("provider") or ""
        default_in_council = bool(body.get("default_in_council"))
        if provider not in _VALID_PROVIDERS:
            raise HTTPException(400, f"Unknown provider: {provider}")
        if not name:
            raise HTTPException(400, "Name is required")
        if not _MODEL_NAME_RE.fullmatch(name):
            raise HTTPException(400, "Name must match [A-Za-z0-9._:/-]+")
        live = request.app.state.knights
        if name in live.settings.models:
            raise HTTPException(400, f"Model {name!r} already exists")
        # supports_vision: caller may provide an explicit value; otherwise use
        # the provider family default (api providers default to True, ollama
        # defaults to False).
        if "supports_vision" in body:
            supports_vision = bool(body["supports_vision"])
        else:
            supports_vision = provider_vision_default(provider)
        new_models = dict(live.settings.models)
        new_models[name] = ModelConfig(
            name=name, provider=provider,
            enabled=True, default_in_council=default_in_council,
            supports_vision=supports_vision,
        )
        live.replace_settings(replace(live.settings, models=new_models), persist=True)
        schedule_price_refresh(live)
        return {"ok": True}

    @app.post("/api/v1/settings/models/{name:path}/delete")
    def api_delete_model(name: str, request: Request) -> dict:
        from dataclasses import replace as _replace
        live = request.app.state.knights
        if name not in live.settings.models:
            raise HTTPException(404)
        new_models = {k: v for k, v in live.settings.models.items() if k != name}
        new_council = live.settings.council
        if live.settings.council.chair_model == name:
            fallback = next((k for k, v in new_models.items() if v.enabled), "")
            new_council = _replace(live.settings.council, chair_model=fallback)
        live.replace_settings(replace(live.settings, models=new_models, council=new_council), persist=True)
        return {"ok": True}

    @app.post("/api/v1/settings/keys")
    async def api_save_keys(request: Request) -> dict:
        body = await request.json()
        live = request.app.state.knights
        new_secrets = dict(live.secrets)
        for k in _API_KEY_NAMES:
            v = (body.get(k) or "").strip()
            if v:
                new_secrets[k] = v
        live.replace_secrets(new_secrets, persist=True)
        return {"ok": True}

    @app.post("/api/v1/settings/keys/test/{family}")
    async def api_test_key(family: str, request: Request) -> dict:
        from knights.providers.base import PreparedInput
        live = request.app.state.knights
        if family not in _VALID_PROVIDERS:
            return {"ok": False, "error": f"Unknown family: {family}"}
        model_cfg = next(
            (m for m in live.settings.models.values()
             if m.provider == family and m.enabled),
            None,
        )
        if model_cfg is None:
            return {
                "ok": False,
                "error": (
                    f"Add an enabled {family} model in Settings → Models first "
                    "(the test pings a real model to verify the key works)."
                ),
            }

        # Accept an unsaved key in the request body so the user can paste-and-
        # test without clicking Save first. If absent, fall back to whatever
        # was persisted via /api/v1/settings/keys. Skipped entirely for
        # keyless families (e.g. ollama) since there's no key to override.
        secrets_for_test = dict(live.secrets)
        if family in _FAMILY_ENV_VAR:
            try:
                body = await request.json()
            except Exception:
                body = {}
            override = (body.get("api_key") or "").strip() if isinstance(body, dict) else ""
            if override:
                secrets_for_test[_FAMILY_ENV_VAR[family]] = override

        try:
            provider = runner.build_provider(
                model_cfg.name, secrets_for_test, live.pricing, live.settings,
            )
            result = await provider.stream(
                system="You are a connectivity test. Reply with the single word: ok",
                user_text="ping",
                prepared=PreparedInput(),
                on_token=lambda _t: None,
            )
            return {"ok": True, "model": model_cfg.name,
                    "tokens": result.tokens_in + result.tokens_out}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    @app.post("/api/v1/settings/council")
    async def api_save_council(request: Request) -> dict:
        from knights.storage.settings import CouncilDefaults
        body = await request.json()
        try:
            max_rounds = int(body.get("max_rounds"))
            stagnation_threshold = float(body.get("stagnation_threshold"))
            chair_model = body.get("chair_model", "")
            vision_model = body.get("vision_model", "")
            default_normalize_mode = body.get("default_normalize_mode", "")
            system_prompt_template = body.get("system_prompt_template", "")
            daily_budget_usd = float(body.get("daily_budget_usd", 0.0))
            monthly_budget_usd = float(body.get("monthly_budget_usd", 0.0))
        except (TypeError, ValueError) as e:
            raise HTTPException(400, f"Invalid body: {e}")
        if max_rounds < 0:
            raise HTTPException(400, "max_rounds must be >= 0")
        if not (0.5 <= stagnation_threshold <= 1.0):
            raise HTTPException(400, "stagnation_threshold must be 0.5..1.0")
        if default_normalize_mode not in ("normalize", "native"):
            raise HTTPException(400, "default_normalize_mode must be 'normalize' or 'native'")
        if daily_budget_usd < 0 or monthly_budget_usd < 0:
            raise HTTPException(400, "Budgets must be non-negative")
        live = request.app.state.knights
        if chair_model and chair_model not in live.settings.models:
            raise HTTPException(400, f"Unknown chair model: {chair_model}")
        if vision_model:
            cfg = live.settings.models.get(vision_model)
            if cfg is None:
                raise HTTPException(400, f"Unknown vision model: {vision_model}")
            if not cfg.supports_vision:
                raise HTTPException(
                    400,
                    f"Vision model {vision_model!r} must have supports_vision=true "
                    f"(enable it in Settings → Models first).",
                )
        new_council = CouncilDefaults(
            max_rounds=max_rounds,
            stagnation_threshold=stagnation_threshold,
            chair_model=chair_model,
            vision_model=vision_model,
            default_normalize_mode=default_normalize_mode,
            system_prompt_template=system_prompt_template,
            daily_budget_usd=daily_budget_usd,
            monthly_budget_usd=monthly_budget_usd,
        )
        live.replace_settings(replace(live.settings, council=new_council), persist=True)
        return {"ok": True}

    @app.post("/api/v1/settings/pricing")
    async def api_save_pricing(request: Request) -> dict:
        body = await request.json()
        rows = body.get("pricing") or []
        if not isinstance(rows, list):
            raise HTTPException(400, "pricing must be a list")
        reset = body.get("reset") or []
        if not isinstance(reset, list) or not all(isinstance(n, str) for n in reset):
            raise HTTPException(400, "reset must be a list of model names")
        # Posted rows are the ones the user edited: they become manual. Rows
        # not mentioned are left alone (a background fetch may have updated them).
        live = request.app.state.knights
        now = utc_now()
        new_pricing: dict[str, ModelPrice] = dict(live.pricing)
        for row in rows:
            try:
                name = row["name"]
                i_in = float(row["input_per_mtok"])
                i_out = float(row["output_per_mtok"])
            except (KeyError, TypeError, ValueError) as e:
                raise HTTPException(400, f"Bad pricing row: {e}")
            if i_in < 0 or i_out < 0:
                raise HTTPException(400, "Prices must be non-negative")
            new_pricing[name] = ModelPrice(i_in, i_out, "manual", now)
        for name in reset:
            if name in new_pricing:
                # The list never confirmed the typed price: no confirmation date.
                new_pricing[name] = replace(new_pricing[name], source="litellm", updated_at=None)
        live.replace_pricing(new_pricing, persist=True)
        if reset:
            schedule_price_refresh(live)
        return {"ok": True}

    @app.post("/api/v1/settings/pricing/refresh")
    async def api_refresh_pricing(request: Request) -> dict:
        live = request.app.state.knights
        changed = await updater.refresh(live)
        return {"changed": changed, "pricing_status": pricing_status(live)}

    @app.post("/api/v1/settings/pricing/auto-update")
    async def api_price_auto_update(request: Request) -> dict:
        body = await request.json()
        enabled = body.get("enabled") if isinstance(body, dict) else None
        if not isinstance(enabled, bool):
            raise HTTPException(400, "enabled must be true or false")
        live = request.app.state.knights
        new_settings = replace(live.settings, pricing=replace(live.settings.pricing, auto_update=enabled))
        live.replace_settings(new_settings, persist=True)
        schedule_price_refresh(live)
        return {"ok": True}

    @app.get("/api/v1/memory")
    def api_get_memory(request: Request) -> dict:
        from knights.storage.memory import load_memory
        live = request.app.state.knights
        return {"text": load_memory(live.data_dir / "memory.md")}

    @app.post("/api/v1/memory")
    async def api_save_memory(request: Request) -> dict:
        from knights.storage.memory import save_memory
        body = await request.json()
        text = body.get("memory_text", "")
        live = request.app.state.knights
        save_memory(live.data_dir / "memory.md", text)
        return {"ok": True}

    @app.post("/api/v1/memory/candidates/{candidate_id}/save")
    def api_memory_candidate_save(candidate_id: int, request: Request) -> dict:
        # Reuse the existing implementation by calling the legacy route's logic.
        from knights.storage.memory import load_memory, save_memory
        live = request.app.state.knights
        candidates = live.db.list_memory_candidates()
        match = next((c for c in candidates if c.id == candidate_id), None)
        if match is None:
            raise HTTPException(404)
        if match.status != "pending":
            return {"ok": False, "error": "already processed"}
        memory_path = live.data_dir / "memory.md"
        existing = load_memory(memory_path)
        prefix = existing if not existing or existing.endswith("\n") else existing + "\n"
        new_text = prefix + f"- {match.content}\n"
        save_memory(memory_path, new_text)
        live.db.update_memory_candidate_status(candidate_id, "saved")
        return {"ok": True}

    @app.post("/api/v1/memory/candidates/{candidate_id}/discard")
    def api_memory_candidate_discard(candidate_id: int, request: Request) -> dict:
        live = request.app.state.knights
        ok = live.db.update_memory_candidate_status(candidate_id, "discarded")
        if not ok:
            raise HTTPException(404)
        return {"ok": True}

    # ---- v1 Session Detail JSON API ----

    @app.get("/api/v1/sessions/{session_id}")
    def api_session_detail(session_id: str, request: Request) -> dict:
        live = request.app.state.knights
        s = live.db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        first_opinions = live.db.list_first_opinions(session_id)
        all_rounds = live.db.list_round_contributions(session_id)
        max_round = max((c.round_index for c in all_rounds), default=0)
        member_id_to_model = assign_member_ids(s.enabled_members)

        rounds = []
        for ri in range(1, max_round + 1):
            contribs = sorted(
                [c for c in all_rounds if c.round_index == ri],
                key=lambda x: x.label_this_round,
            )
            maj = _compute_round_majority(contribs)
            rounds.append({
                "index": ri,
                "label_map": live.db.get_label_map(session_id, ri) or {},
                # Objective majority — server-computed from position-noun clustering.
                # Frontend uses this to surface "voted agree but in minority" /
                # "voted disagree but in majority" mismatches against the
                # subjective per-member vote field.
                "majority_position": maj["display"],
                "majority_count": maj["count"],
                "majority_total": maj["total"],
                "majority_clear": maj["clear"],
                "contributions": [
                    {
                        "member_id": c.member_id,
                        "label": c.label_this_round,
                        "real_model": member_id_to_model.get(c.member_id, c.member_id),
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
                    for c in contribs
                ],
            })

        synthesis = live.db.get_synthesis(session_id)
        synthesis_obj = None
        if synthesis:
            synthesis_obj = {
                "content": synthesis.content,
                "dissent_summary": synthesis.dissent_summary,
                "chair_model": synthesis.chair_model,
                "tokens_in": synthesis.tokens_in,
                "tokens_out": synthesis.tokens_out,
                "cost_usd": synthesis.cost_usd,
            }

        # Sum tokens/cost across BOTH first_opinions and round_contributions
        # for each member. Earlier this method only counted round 0, so the
        # cost footer would shrink to round-0 numbers as soon as a session
        # finalized — even though the runner had charged us for every round.
        per_member_totals: dict[str, dict[str, float]] = {
            mid: {"tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
            for mid in member_id_to_model
        }
        opinion_by_member = {o.member_id: o for o in first_opinions}
        for mid in member_id_to_model:
            op = opinion_by_member.get(mid)
            if op:
                per_member_totals[mid]["tokens_in"] += op.tokens_in
                per_member_totals[mid]["tokens_out"] += op.tokens_out
                per_member_totals[mid]["cost_usd"] += op.cost_usd
        for c in all_rounds:
            bucket = per_member_totals.get(c.member_id)
            if bucket is None:
                # Member id not in the session's enabled_members — defensive
                # for legacy data. Skip rather than synthesize a row.
                continue
            bucket["tokens_in"] += c.tokens_in
            bucket["tokens_out"] += c.tokens_out
            bucket["cost_usd"] += c.cost_usd
        per_member = [
            {
                "member_id": mid,
                "model": model,
                **per_member_totals[mid],
            }
            for mid, model in member_id_to_model.items()
        ]

        return {
            "session": {
                "id": s.id,
                "title": s.title,
                "query": s.query,
                "status": s.status,
                "stop_reason": s.stop_reason,
                "created_at": s.created_at,
                "enabled_members": s.enabled_members,
                "normalize_mode": s.normalize_mode,
                "devils_advocate": s.devils_advocate,
                "total_rounds": s.total_rounds,
                "total_cost_usd": s.total_cost_usd,
                "roles": s.roles,
                "temperatures": s.temperatures,
                "synthesis_error": s.synthesis_error,
                "max_rounds_override": s.max_rounds_override,
                "stagnation_threshold_override": s.stagnation_threshold_override,
                "stagnation_patience_override": s.stagnation_patience_override,
                "vision_model_override": s.vision_model_override,
            },
            "first_opinions": [
                {
                    "member_id": o.member_id,
                    "real_model": o.real_model,
                    "content": o.content,
                    "tokens_in": o.tokens_in,
                    "tokens_out": o.tokens_out,
                    "cost_usd": o.cost_usd,
                }
                for o in first_opinions
            ],
            "rounds": rounds,
            "synthesis": synthesis_obj,
            "session_files": [
                {
                    "filename": f.filename,
                    "original_name": f.original_name,
                    "mime": f.mime,
                    "size_bytes": f.size_bytes,
                }
                for f in live.db.list_session_files(session_id)
            ],
            "clarifications": [
                {
                    "id": c.id,
                    "round_index": c.round_index,
                    "text": c.text,
                    "created_at": c.created_at,
                }
                for c in live.db.list_session_clarifications(session_id)
            ],
            "vision_summaries": [
                {
                    "id": v.id,
                    "source": v.source,
                    "summary": v.summary,
                    "real_model": v.real_model,
                    "tokens_in": v.tokens_in,
                    "tokens_out": v.tokens_out,
                    "cost_usd": v.cost_usd,
                    "created_at": v.created_at,
                }
                for v in live.db.list_vision_summaries(session_id)
            ],
            "member_id_to_model": member_id_to_model,
            "per_member": per_member,
            "total_tokens_in": sum(p["tokens_in"] for p in per_member),
            "total_tokens_out": sum(p["tokens_out"] for p in per_member),
        }

    @app.post("/api/v1/sessions/{session_id}/clarification")
    async def api_add_clarification(session_id: str, request: Request) -> dict:
        """Inject a user clarification that the runner will pick up at the
        start of the next debate round. Carry-forward semantics: every
        subsequent round sees all earlier clarifications too."""
        live = request.app.state.knights
        s = live.db.get_session(session_id)
        if s is None:
            raise HTTPException(404, "Session not found")
        if s.status != "running":
            raise HTTPException(409, "Session is not running; clarifications only apply during an active debate")
        body = await request.json()
        text = (body.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "text is required")
        if len(text) > 4000:
            raise HTTPException(400, "Clarification text is too long (4000 char max)")
        # Compute the next round the runner will run. Two cases:
        #   1. A round is currently in flight (bus.current_round is set) —
        #      target the round AFTER it, since the in-flight one is already
        #      locked with its prompt.
        #   2. Between rounds, or before any round has started —
        #      target total_rounds + 1 (the first not-yet-run round).
        bus = runner.get_bus(session_id)
        if bus is not None and bus.current_round is not None:
            next_round = bus.current_round + 1
        else:
            next_round = (s.total_rounds or 0) + 1
        clarif_id = live.db.save_session_clarification(
            session_id=session_id, round_index=next_round, text=text,
        )
        # Push SSE event so the SPA can render the clarification inline
        # without a refetch.
        if bus is not None:
            await bus.push({
                "event": "clarification_added",
                "data": {
                    "id": clarif_id,
                    "round_index": next_round,
                    "text": text,
                },
            })
        return {"ok": True, "id": clarif_id, "round_index": next_round}

    @app.post("/api/v1/sessions/{session_id}/stop")
    def api_session_stop(session_id: str, request: Request) -> dict:
        live = request.app.state.knights
        s = live.db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        live.db.set_session_cancelled(session_id)
        # Live cancellation: signal the runner's bus to cancel in-flight
        # provider streams. Without this, Stop only takes effect at the next
        # round boundary, which can be 30+ seconds away on long calls.
        bus = runner.get_bus(session_id)
        if bus is not None:
            bus.request_cancel()
        else:
            # No runner owns it (server restarted mid-debate): nothing will
            # ever finish it, so end it here or it stays undeletable.
            live.db.mark_running_interrupted(
                session_id, status="cancelled", stop_reason="cancelled",
            )
        return {"ok": True}

    @app.delete("/api/v1/sessions/{session_id}")
    def api_session_delete(session_id: str, request: Request) -> dict:
        live = request.app.state.knights
        s = live.db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        # Don't delete a running session — the runner's still writing to it
        # and FK cascade would orphan its in-flight inserts mid-call. Caller
        # should hit /stop first, then delete after it terminates.
        if s.status == "running":
            raise HTTPException(409, "Stop the session before deleting it")
        # Remove uploaded files from disk; the DB cascade handles rows.
        for f in live.db.list_session_files(session_id):
            try:
                Path(f.path).unlink(missing_ok=True)
            except OSError:
                pass
        live.db.delete_session(session_id)
        return {"ok": True}

    @app.delete("/api/v1/memory")
    def api_memory_wipe(request: Request) -> dict:
        from knights.storage.memory import save_memory
        live = request.app.state.knights
        save_memory(live.data_dir / "memory.md", "")
        return {"ok": True}

    @app.get("/api/v1/spend")
    def api_spend(request: Request) -> dict:
        live = request.app.state.knights
        # Same local-tz-converted-to-UTC boundaries as the cap pre-flight, so
        # the dashboard reads the same number that gates new sessions.
        day_start, month_start = _local_period_starts_utc()
        c = live.settings.council
        return {
            "today_usd": live.db.spend_since(day_start),
            "this_month_usd": live.db.spend_since(month_start),
            "daily_budget_usd": c.daily_budget_usd,
            "monthly_budget_usd": c.monthly_budget_usd,
            "per_model_today": live.db.spend_per_model_since(day_start),
            "per_model_this_month": live.db.spend_per_model_since(month_start),
            # Their costs count as $0, so the caps can't see them.
            "unknown_models": unknown_models(live.pricing, live.settings.models),
        }

    @app.get("/api/v1/sessions/{session_id}/export")
    def api_session_export(session_id: str, request: Request):
        from fastapi.responses import PlainTextResponse
        from knights.web.export import render_markdown
        from knights.files.sanitize import sanitize_filename
        live = request.app.state.knights
        s = live.db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        first_opinions = live.db.list_first_opinions(session_id)
        all_rounds = live.db.list_round_contributions(session_id)
        max_round = max((c.round_index for c in all_rounds), default=0)
        rounds = [
            [c for c in all_rounds if c.round_index == ri]
            for ri in range(1, max_round + 1)
        ]
        label_maps = {
            ri: live.db.get_label_map(session_id, ri) or {}
            for ri in range(1, max_round + 1)
        }
        body = render_markdown(
            session=s, first_opinions=first_opinions, rounds=rounds,
            label_maps=label_maps, synthesis=live.db.get_synthesis(session_id),
            session_files=live.db.list_session_files(session_id),
        )
        from urllib.parse import quote
        filename = sanitize_filename((s.title or s.query)[:60]) + ".md"
        # RFC 5987 filename*= uses percent-encoded UTF-8; the regular filename=
        # is kept for legacy clients but our sanitize_filename already restricts
        # the charset so quoting is a defensive double-belt.
        encoded = quote(filename, safe="")
        return PlainTextResponse(
            body, media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition":
                    f'attachment; filename="{filename}"; filename*=UTF-8\'\'{encoded}',
            },
        )

    @app.post("/api/v1/sessions/{session_id}/rerun")
    async def api_session_rerun(session_id: str, request: Request) -> dict:
        live = request.app.state.knights
        original = live.db.get_session(session_id)
        if original is None:
            raise HTTPException(404)
        _check_spend_caps(live)
        new_session = Session.new(
            query=original.query, enabled_members=list(original.enabled_members),
        )
        new_session.normalize_mode = original.normalize_mode
        new_session.devils_advocate = original.devils_advocate
        # Inherit the original's chair if it was snapshotted; if the original
        # predates the snapshot fix (chair_model="") fall back to the live
        # settings rather than to nothing — otherwise the rerun would silently
        # use whatever's configured *now*, which is what the snapshot is meant
        # to prevent.
        new_session.chair_model = original.chair_model or live.settings.council.chair_model
        new_session.roles = dict(original.roles)
        new_session.temperatures = dict(original.temperatures)
        # Carry over per-session overrides so a rerun reproduces the same
        # max_rounds / stagnation parameters the original used.
        new_session.max_rounds_override = original.max_rounds_override
        new_session.stagnation_threshold_override = original.stagnation_threshold_override
        new_session.stagnation_patience_override = original.stagnation_patience_override
        new_session.vision_model_override = original.vision_model_override
        live.db.create_session(new_session)
        # Copy uploaded files into the new session's uploads dir. Sharing
        # paths with the original would mean deleting the original's files
        # also breaks reruns; refcounting is overkill for a local app.
        old_files = live.db.list_session_files(session_id)
        if old_files:
            new_uploads = live.data_dir / "uploads" / new_session.id
            new_uploads.mkdir(parents=True, exist_ok=True)
            for sf in old_files:
                new_path = new_uploads / sf.filename
                try:
                    await asyncio.to_thread(shutil.copyfile, sf.path, new_path)
                except FileNotFoundError:
                    # Original was already deleted on disk; skip — the row
                    # carrying its metadata isn't useful without the bytes.
                    continue
                live.db.save_session_file(SessionFile(
                    session_id=new_session.id,
                    filename=sf.filename,
                    original_name=sf.original_name,
                    mime=sf.mime,
                    size_bytes=sf.size_bytes,
                    path=str(new_path),
                ))
        runner.register_bus(new_session.id)
        task = asyncio.create_task(runner.run_session(
            db=live.db, settings=live.settings, secrets=live.secrets,
            pricing=live.pricing, session=new_session, data_dir=live.data_dir,
        ))
        runner.track_task(task)
        return {"session_id": new_session.id}

    @app.get("/")
    def home_redirect(q: str = "") -> RedirectResponse:
        # Root always redirects to the SPA. The legacy Jinja templates and
        # their /sessions/{id} / /settings/* routes were retired in Phase E;
        # only /api/v1/*, /api/council/{id}/stream (SSE), and /app/* remain.
        target = "/app/" + (f"?q={q}" if q else "")
        return RedirectResponse(target, status_code=307)

    @app.get("/api/council/{session_id}/stream")
    async def stream(session_id: str) -> StreamingResponse:
        # SSE event stream — used by the SPA's session detail view.
        bus = runner.get_bus(session_id)
        if bus is None:
            raise HTTPException(404, "Session not running or already finished")
        return StreamingResponse(
            sse_stream(bus),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app

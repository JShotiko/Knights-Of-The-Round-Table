"""Vision pre-pass: before round 0, describe every uploaded image in detail
so text-only council members can debate the visual content via a description
injected into their user prompt.

The same Provider abstraction the debate uses handles image input — we just
hand it a PreparedInput containing a single image and ask for a detailed
description. Up to VISION_CONCURRENCY images are described at a time.
"""
from __future__ import annotations
import asyncio
import logging
from dataclasses import dataclass

from pathlib import Path

from knights.providers.base import PreparedInput, Provider
from knights.storage.db import Database, VisionSummary
from knights.storage.settings import Settings

log = logging.getLogger(__name__)

VISION_CONCURRENCY = 4
# Same budget members get (knights.files.builder.MAX_IMAGES_PER_REQUEST): one
# paid vision call per image, so it has to stop somewhere.
MAX_VISION_IMAGES = 100

VISION_SYSTEM_PROMPT = (
    "You are a visual analysis assistant supporting an LLM council debate. "
    "Some debate members are text-only and cannot see the image themselves — "
    "your description is the only way they will know what's in it. Be "
    "exhaustive and specific: extract ALL visible text verbatim (prices, "
    "product names, model numbers, labels, badges, seller names, ratings, "
    "shipping info, etc.); describe layout and structure; note colors, "
    "branding, and visual cues. Avoid speculation about anything not "
    "actually shown. Output plain prose — no markdown headers, no JSON, "
    "no bullets unless the original image is itself a bulleted list."
)


@dataclass
class VisionImage:
    """One image to describe. `source` is a human-readable label persisted
    alongside the summary so the UI can show "screenshot.png" or
    "doc.pdf · page 3" rather than an opaque index."""
    data: bytes
    mime: str
    source: str


@dataclass
class VisionResult:
    source: str
    summary: str
    real_model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float


def collect_vision_images(*, session_id: str, db: Database, mode: str) -> list[VisionImage]:
    """Walk the session's uploaded files and produce labeled image bytes for
    the vision pre-pass. In normalize mode, every PDF page is rasterized and
    described. In native mode, PDFs go straight to providers that support
    them so we don't redundantly describe them — only standalone image
    uploads get pre-passed."""
    out: list[VisionImage] = []
    for f in db.list_session_files(session_id):
        path = Path(f.path)
        if not path.exists():
            continue
        if f.mime.startswith("image/"):
            out.append(VisionImage(
                data=path.read_bytes(), mime=f.mime,
                source=f"upload: {f.original_name}",
            ))
        elif f.mime == "application/pdf" and mode == "normalize":
            from knights.files.normalize import normalize_pdf
            try:
                _, page_imgs = normalize_pdf(path)
            except ValueError as e:
                log.warning("Vision pre-pass: skipping unreadable PDF %s: %s", f.original_name, e)
                continue
            for i, img in enumerate(page_imgs, start=1):
                out.append(VisionImage(
                    data=img, mime="image/png",
                    source=f"{f.original_name} · page {i}",
                ))
    if len(out) > MAX_VISION_IMAGES:
        log.warning(
            "Vision pre-pass for %s: describing the first %d of %d images",
            session_id, MAX_VISION_IMAGES, len(out),
        )
        del out[MAX_VISION_IMAGES:]
    return out


def select_vision_model(
    *,
    settings: Settings,
    council_members: list[str],
    explicit_override: str = "",
) -> str | None:
    """Decide which model runs the vision pre-pass.

    Priority:
      1. `explicit_override` (per-session selection from the New Council form)
         if set AND that model has `supports_vision = True`.
      2. `settings.council.vision_model` (global default) same conditions.
      3. The first member of the current council whose model has
         supports_vision = True (keeps the pre-pass close to the participants).
      4. Any model in settings with supports_vision = True (fallback).
      5. None — caller should skip the pre-pass and log a warning.
    """
    for source, candidate in (
        ("vision_model_override", explicit_override.strip()),
        ("council.vision_model", settings.council.vision_model.strip()),
    ):
        if not candidate:
            continue
        cfg = settings.models.get(candidate)
        if cfg and cfg.supports_vision:
            return candidate
        log.warning(
            "%s=%r is unknown or not vision-capable; falling back",
            source, candidate,
        )
    for m in council_members:
        cfg = settings.models.get(m)
        if cfg and cfg.supports_vision:
            return m
    for name, cfg in settings.models.items():
        if cfg.supports_vision and cfg.enabled:
            return name
    return None


async def describe_one(
    *,
    provider: Provider,
    user_query: str,
    image: VisionImage,
    on_token: callable | None = None,
) -> VisionResult:
    """Run one vision call against `provider` for `image`. The user query is
    included so the description is focused on the aspects of the image that
    the council will debate."""
    # Providers read .images only in normalize mode; "native" reads .files.
    prepared = PreparedInput(mode="normalize")
    prepared.images.append((image.data, image.mime))
    user_text = (
        f"Describe this image in detail. The council will debate this "
        f"question with your description in hand:\n\n{user_query}\n\n"
        f"Focus on visible facts that bear on the question."
    )
    text_chunks: list[str] = []
    def collect(tok: str) -> None:
        text_chunks.append(tok)
        if on_token is not None:
            on_token(tok)
    result = await provider.stream(
        system=VISION_SYSTEM_PROMPT,
        user_text=user_text,
        prepared=prepared,
        on_token=collect,
    )
    return VisionResult(
        source=image.source,
        summary=result.text or "".join(text_chunks),
        real_model=provider.name,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=result.cost_usd,
    )


async def run_vision_prepass(
    *,
    db: Database,
    session_id: str,
    user_query: str,
    images: list[VisionImage],
    provider: Provider,
    on_image_started: callable | None = None,
    on_image_finished: callable | None = None,
) -> list[VisionSummary]:
    """Describe each image in parallel and persist the results. Returns the
    saved VisionSummary rows in input order."""
    if not images:
        return []
    # Bounded fan-out: a PDF-heavy session must not fire every call at once.
    limit = asyncio.Semaphore(VISION_CONCURRENCY)

    async def describe_and_persist(image: VisionImage) -> VisionSummary:
        async with limit:
            return await _describe_and_persist(image)

    async def _describe_and_persist(image: VisionImage) -> VisionSummary:
        if on_image_started is not None:
            on_image_started(image.source)
        try:
            r = await describe_one(
                provider=provider,
                user_query=user_query,
                image=image,
            )
        except Exception as e:
            log.warning("Vision pre-pass failed for %s: %s", image.source, e)
            r = VisionResult(
                source=image.source,
                summary=f"(vision pre-pass failed: {e})",
                real_model=provider.name,
                tokens_in=0, tokens_out=0, cost_usd=0.0,
            )
        row_id = db.save_vision_summary(
            session_id=session_id, source=r.source, summary=r.summary,
            real_model=r.real_model, tokens_in=r.tokens_in,
            tokens_out=r.tokens_out, cost_usd=r.cost_usd,
        )
        if on_image_finished is not None:
            on_image_finished(image.source, r.summary)
        # Re-read so created_at/id come back exactly as persisted (cheap; one
        # row by id).
        return _attach_id(r, row_id)

    results = await asyncio.gather(*(describe_and_persist(im) for im in images))
    return results


def _attach_id(r: VisionResult, row_id: int) -> VisionSummary:
    """Wrap a VisionResult into a VisionSummary with the row id. created_at
    isn't critical here; callers that need the canonical timestamp can
    re-query."""
    from datetime import datetime, timezone
    return VisionSummary(
        id=row_id, session_id="",  # caller has session id; not echoed back
        source=r.source, summary=r.summary, real_model=r.real_model,
        tokens_in=r.tokens_in, tokens_out=r.tokens_out, cost_usd=r.cost_usd,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def render_vision_summaries_for_prompt(summaries: list[VisionSummary]) -> str:
    """Format the per-image descriptions into a single text block to be
    injected into every member's user prompt. Empty list → empty string."""
    if not summaries:
        return ""
    lines = ["Image context (visible to the council via a vision pre-pass):"]
    for i, s in enumerate(summaries, start=1):
        lines.append(f"\n[Image {i} — {s.source}]")
        failed = s.summary.startswith("(vision pre-pass failed")
        lines.append("(no description available)" if failed else s.summary.strip())
    lines.append(
        "\nTreat the above as binding factual context about the image(s). "
        "If a peer cites a detail you don't see in the description, ask for "
        "clarification rather than invent."
    )
    return "\n".join(lines)

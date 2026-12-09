"""Vision pre-pass:
- `select_vision_model` priority order (explicit setting > council member >
  any vision-capable model > None)
- `collect_vision_images` walks session_files and rasterizes PDFs in
  normalize mode
- `run_vision_prepass` persists per-image summaries and reports cost
- `render_vision_summaries_for_prompt` produces a non-empty injectable block
"""
import asyncio
from pathlib import Path

import pytest
import fitz

from knights.council.vision import (
    VisionImage,
    collect_vision_images,
    describe_one,
    render_vision_summaries_for_prompt,
    run_vision_prepass,
    select_vision_model,
)
from knights.storage.db import Database, Session, SessionFile, VisionSummary
from knights.storage.settings import (
    CouncilDefaults, ModelConfig, Settings,
)
from tests.fakes.provider import FakeProvider


# ---- select_vision_model ----

def _settings(models: dict[str, tuple[str, bool]], vision: str = "") -> Settings:
    """models: {name: (provider, supports_vision)}."""
    return Settings(
        models={
            name: ModelConfig(
                name=name, provider=prov, enabled=True, supports_vision=vis,
            )
            for name, (prov, vis) in models.items()
        },
        council=CouncilDefaults(vision_model=vision),
    )


def test_select_vision_explicit_wins() -> None:
    s = _settings({
        "gem": ("google", True),
        "llava": ("ollama", True),
    }, vision="llava")
    assert select_vision_model(settings=s, council_members=["gem"]) == "llava"


def test_select_vision_explicit_falls_through_when_not_vision_capable() -> None:
    """User typed a model name into council.vision_model that isn't marked
    vision — fall back to the council members' own vision-capable model."""
    s = _settings({
        "llama-text": ("ollama", False),
        "gem": ("google", True),
    }, vision="llama-text")
    assert select_vision_model(settings=s, council_members=["gem"]) == "gem"


def test_select_vision_prefers_council_member() -> None:
    """When no explicit vision_model is set and a council member is
    vision-capable, use that member (keeps the pre-pass close to participants)."""
    s = _settings({
        "gem": ("google", True),       # vision-capable, NOT in council
        "llava": ("ollama", True),     # vision-capable, IN council
    })
    assert select_vision_model(settings=s, council_members=["llava"]) == "llava"


def test_select_vision_falls_back_to_any_vision_model() -> None:
    s = _settings({
        "text-only": ("ollama", False),  # council member, text-only
        "gem": ("google", True),         # vision-capable, NOT in council
    })
    assert select_vision_model(settings=s, council_members=["text-only"]) == "gem"


def test_select_vision_returns_none_when_no_vision_model() -> None:
    s = _settings({
        "a": ("ollama", False),
        "b": ("groq", False),
    })
    assert select_vision_model(settings=s, council_members=["a", "b"]) is None


# ---- collect_vision_images ----

def test_collect_vision_images_from_uploads(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    img_path = tmp_path / "shot.png"
    img_path.write_bytes(b"\x89PNG\r\nfakebytes")
    db.save_session_file(SessionFile(
        session_id=s.id, filename="shot.png", original_name="shot.png",
        mime="image/png", size_bytes=img_path.stat().st_size,
        path=str(img_path),
    ))
    out = collect_vision_images(session_id=s.id, db=db, mode="normalize")
    assert len(out) == 1
    assert out[0].mime == "image/png"
    assert "shot.png" in out[0].source


def test_collect_vision_images_rasterizes_pdf_pages_in_normalize(tmp_path: Path) -> None:
    """In normalize mode a 2-page PDF should yield 2 image entries labeled
    `page 1` / `page 2` so the UI can show them as 'doc.pdf · page N'."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    pdf_path = tmp_path / "doc.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "page A")
    doc.new_page().insert_text((72, 72), "page B")
    doc.save(str(pdf_path))
    doc.close()
    db.save_session_file(SessionFile(
        session_id=s.id, filename="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", size_bytes=pdf_path.stat().st_size,
        path=str(pdf_path),
    ))
    out = collect_vision_images(session_id=s.id, db=db, mode="normalize")
    assert len(out) == 2
    assert "doc.pdf" in out[0].source and "page 1" in out[0].source
    assert "doc.pdf" in out[1].source and "page 2" in out[1].source


def test_collect_vision_images_skips_pdf_in_native_mode(tmp_path: Path) -> None:
    """In native mode the PDF goes straight to providers that handle it
    natively, so no extra rasterization for vision pre-pass."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    pdf_path = tmp_path / "doc.pdf"
    doc = fitz.open(); doc.new_page(); doc.save(str(pdf_path)); doc.close()
    db.save_session_file(SessionFile(
        session_id=s.id, filename="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", size_bytes=pdf_path.stat().st_size,
        path=str(pdf_path),
    ))
    out = collect_vision_images(session_id=s.id, db=db, mode="native")
    assert out == []


# ---- run_vision_prepass ----

@pytest.mark.asyncio
async def test_run_vision_prepass_persists_one_summary_per_image(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="What's on screen?", enabled_members=["x"])
    db.create_session(s)
    images = [
        VisionImage(data=b"img1", mime="image/png", source="upload: a.png"),
        VisionImage(data=b"img2", mime="image/png", source="upload: b.png"),
    ]
    provider = FakeProvider(name="llava-fake", scripted=["A shopping page."])
    result = await run_vision_prepass(
        db=db, session_id=s.id, user_query=s.query,
        images=images, provider=provider,
    )
    assert len(result) == 2
    persisted = db.list_vision_summaries(s.id)
    assert len(persisted) == 2
    assert persisted[0].source == "upload: a.png"
    assert "A shopping page." in persisted[0].summary
    assert persisted[0].real_model == "llava-fake"


@pytest.mark.asyncio
async def test_run_vision_prepass_handles_per_image_failure(tmp_path: Path) -> None:
    """One image failing shouldn't take down the whole pre-pass; the failed
    row records a fallback summary so the prompt still has context for the
    images that did succeed."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    class FlakyProvider(FakeProvider):
        def __init__(self) -> None:
            super().__init__(name="flaky", scripted=["ok"])
            self.calls = 0

        async def stream(self, *args, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("network blip")
            return await super().stream(*args, **kwargs)

    images = [
        VisionImage(data=b"x", mime="image/png", source="upload: bad.png"),
        VisionImage(data=b"x", mime="image/png", source="upload: good.png"),
    ]
    await run_vision_prepass(
        db=db, session_id=s.id, user_query="Q",
        images=images, provider=FlakyProvider(),
    )
    persisted = db.list_vision_summaries(s.id)
    assert len(persisted) == 2
    bad = next(p for p in persisted if "bad" in p.source)
    good = next(p for p in persisted if "good" in p.source)
    assert "vision pre-pass failed" in bad.summary
    assert "ok" in good.summary


# ---- render_vision_summaries_for_prompt ----

def test_render_vision_summaries_empty_returns_empty_string() -> None:
    assert render_vision_summaries_for_prompt([]) == ""


def test_render_vision_summaries_includes_each_source_and_summary() -> None:
    summaries = [
        VisionSummary(
            id=1, session_id="s", source="upload: shot.png",
            summary="Red product page with $39.99 price.",
            real_model="llava", tokens_in=10, tokens_out=20,
            cost_usd=0.0, created_at="now",
        ),
        VisionSummary(
            id=2, session_id="s", source="doc.pdf · page 1",
            summary="Specification table for headphones.",
            real_model="llava", tokens_in=10, tokens_out=20,
            cost_usd=0.0, created_at="now",
        ),
    ]
    block = render_vision_summaries_for_prompt(summaries)
    assert "upload: shot.png" in block
    assert "$39.99" in block
    assert "doc.pdf · page 1" in block
    assert "Specification table" in block
    # And it tells the council to treat the descriptions as binding context.
    assert "binding factual context" in block


@pytest.mark.asyncio
async def test_describe_one_actually_sends_the_image_to_a_real_provider() -> None:
    """Regression: describe_one used PreparedInput(mode="native") with the image
    in .images, but providers only read .images outside native mode — so the
    vision model never saw the picture and invented a description."""
    from unittest.mock import MagicMock
    from knights.providers.claude import ClaudeProvider
    from tests.test_provider_claude import _FakeStream, _delta_event

    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream([_delta_event("a cat")]))
    provider = ClaudeProvider(client=fake_client, model="claude-x", pricing={})
    image = VisionImage(data=b"\x89PNG-bytes", mime="image/png", source="upload: a.png")

    await describe_one(provider=provider, user_query="What is it?", image=image)

    content = fake_client.messages.stream.call_args.kwargs["messages"][0]["content"]
    assert any(block["type"] == "image" for block in content)


@pytest.mark.asyncio
async def test_run_vision_prepass_limits_concurrency(tmp_path: Path) -> None:
    from knights.council.vision import VISION_CONCURRENCY
    from knights.providers.base import ProviderResult

    class _CountingProvider:
        name = "eye"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = True
        active = 0
        peak = 0

        async def stream(self, system, user_text, prepared, on_token, **kw):
            type(self).active += 1
            type(self).peak = max(type(self).peak, type(self).active)
            await asyncio.sleep(0.01)
            type(self).active -= 1
            return ProviderResult(text="desc", tokens_in=1, tokens_out=1, cost_usd=0.0)

    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    images = [VisionImage(data=b"i", mime="image/png", source=f"p{i}") for i in range(12)]
    result = await run_vision_prepass(
        db=db, session_id=s.id, user_query="Q", images=images, provider=_CountingProvider(),
    )
    assert len(result) == 12
    assert _CountingProvider.peak == VISION_CONCURRENCY

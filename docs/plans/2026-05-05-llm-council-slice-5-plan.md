# Knights of the Round Table — Slice 5 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Let the user attach jpg, png, pdf, txt, md files to a council session. Two modes per run: **Normalize** (PyMuPDF extracts PDF text and renders each page as a PNG; every provider sees the same text + images) and **Native** (each provider receives the original PDF natively when supported; falls back to normalize for files the provider can't handle natively).

**Architecture:** New `knights/files/` module with `normalize.py` (PyMuPDF) and `passthrough.py`. New `session_files` DB table + `data/uploads/<session-id>/` filesystem. Form-data multipart upload on the New Council form. Each provider's `stream()` gains image and PDF handling — text-only fallback already in place from Slice 1. The runner builds a `PreparedInput` once per session and passes it into `run_first_opinion` and `run_debate_round`.

**Tech Stack additions:** `pymupdf>=1.24` (no Pillow needed — PyMuPDF can render directly to PNG bytes).

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`

**Snapshot points:** clean working state, all tests pass.

---

## Slice 5 scope

**In:**
- File upload UI (drag/drop or file input on the home form, multi-file).
- Multipart parsing + server-side filename sanitization.
- `session_files` DB table + `data/uploads/<session-id>/` filesystem with the original sanitized filename.
- `files/normalize.py` (PyMuPDF) — PDF → text + page PNGs at 150 DPI; jpg/png pass-through; txt/md as text.
- `files/passthrough.py` — minimal wrapper that loads each file as a `PreparedFile` for native delivery.
- Per-run **Normalize** vs **Native** toggle on the form (default: normalize).
- Provider extensions:
  - **Claude**: native image + native PDF (base64 document blocks).
  - **OpenAI / Grok**: native image (data URL); PDF in native mode falls back to normalize for that file with a logged warning.
  - **Gemini**: native image + native PDF via `Part.from_bytes`.
- Pre-flight size guard: reject any single file > 50 MB; total session > 200 MB.
- Round-0 wiring: `run_session` builds the `PreparedInput` from disk and passes it into every provider call (round 0 + every debate round).
- Session detail page renders attached file names (no preview yet — future polish).

**Out (deferred to Slice 6 / future):**
- Token-budget pre-flight (estimate before submit).
- Per-page image preview in the UI.
- OpenAI Files API integration (use normalize fallback in this slice).
- Markdown / Word / Excel format support beyond txt/md.

---

## Task 0: pyproject.toml — add `pymupdf` dep

Add to `dependencies`:

```
"pymupdf>=1.24",
```

Run `.venv/bin/python -m pip install -e ".[dev]"`. Verify `import fitz; print(fitz.__doc__)` works.

---

## Task 1: DB schema — `session_files` table + dataclass + CRUD

**Files:**
- Modify: `knights/storage/db.py` — extend `SCHEMA`, add `SessionFile` dataclass + `save_session_file` + `list_session_files`
- Modify: `tests/test_storage_db.py` — append CRUD tests

```sql
CREATE TABLE IF NOT EXISTS session_files (
    session_id TEXT NOT NULL,
    filename TEXT NOT NULL,         -- sanitized name on disk
    original_name TEXT NOT NULL,    -- as uploaded
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    path TEXT NOT NULL,             -- absolute or data-relative path to bytes
    PRIMARY KEY (session_id, filename),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
```

`SessionFile` dataclass + `save_session_file` + `list_session_files` are simple and follow the same pattern as `RoundContribution`.

---

## Task 2: `files/passthrough.py` — load files from disk

**Files:**
- Create: `knights/files/__init__.py` (empty)
- Create: `knights/files/passthrough.py`
- Create: `tests/test_files_passthrough.py`

```python
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PreparedFile:
    """An uploaded file ready to be sent to a provider in native mode."""
    name: str           # sanitized filename
    original_name: str  # as uploaded
    mime: str           # "image/png", "application/pdf", "text/plain", etc.
    data: bytes


def load_native(path: Path, original_name: str, mime: str) -> PreparedFile:
    return PreparedFile(
        name=path.name,
        original_name=original_name,
        mime=mime,
        data=path.read_bytes(),
    )
```

Tests: round-trip a small file; the loaded `data` matches the bytes on disk.

---

## Task 3: `files/normalize.py` — PyMuPDF normalize

**Files:**
- Create: `knights/files/normalize.py`
- Create: `tests/test_files_normalize.py` (uses tiny synthetic PDFs and PNGs created on the fly)

```python
from __future__ import annotations
from pathlib import Path

import fitz  # pymupdf


_DPI = 150  # render PDF pages at 150 DPI


def normalize_pdf(path: Path) -> tuple[list[str], list[bytes]]:
    """Return (text_chunks, page_images) for a PDF.

    text_chunks: one string per page (joined by \\n\\n on caller side if needed).
    page_images: PNG bytes per page rendered at _DPI dpi.
    """
    doc = fitz.open(path)
    try:
        text_chunks: list[str] = []
        page_images: list[bytes] = []
        for page in doc:
            text_chunks.append(page.get_text())
            pix = page.get_pixmap(dpi=_DPI)
            page_images.append(pix.tobytes(output="png"))
        return text_chunks, page_images
    finally:
        doc.close()


def load_image(path: Path) -> bytes:
    return path.read_bytes()


def load_text(path: Path) -> str:
    return path.read_text(errors="replace")
```

Tests:
- Build a 1-page PDF with PyMuPDF in tmp_path, normalize it, assert text matches and image bytes start with `\x89PNG`.
- Round-trip PNG/JPG via `load_image`.
- Round-trip txt via `load_text` with non-UTF-8 bytes (e.g., `b"caf\xe9"`) replaced by U+FFFD.

---

## Task 4: `PreparedInput` extension + `prepare_inputs(session, mode)` builder

**Files:**
- Modify: `knights/providers/base.py` — `PreparedInput` gains `files: list[PreparedFile]` (defaults `[]`); old fields kept for back-compat
- Create: `knights/files/builder.py` — `prepare_inputs(session_id, db, uploads_dir, mode)` builds the `PreparedInput`
- Create: `tests/test_files_builder.py`

```python
@dataclass
class PreparedInput:
    text_chunks: list[str] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    raw_files: list[Path] = field(default_factory=list)   # legacy, used by builder internally
    files: list[PreparedFile] = field(default_factory=list)   # NEW: native-mode delivery
    mode: str = "normalize"   # NEW: "normalize" | "native"
```

`builder.py`:
```python
from knights.files.normalize import normalize_pdf, load_image, load_text
from knights.files.passthrough import load_native, PreparedFile
from knights.providers.base import PreparedInput
from knights.storage.db import Database


def prepare_inputs(*, session_id: str, db: Database, mode: str) -> PreparedInput:
    files = db.list_session_files(session_id)
    out = PreparedInput(mode=mode)
    for f in files:
        path = Path(f.path)
        if mode == "native":
            out.files.append(load_native(path, f.original_name, f.mime))
            # For images and txt/md we ALSO populate the legacy fields so providers
            # that haven't migrated still receive them.
            if f.mime.startswith("image/"):
                out.images.append(path.read_bytes())
            elif f.mime in ("text/plain", "text/markdown"):
                out.text_chunks.append(load_text(path))
        else:  # normalize
            if f.mime == "application/pdf":
                tc, imgs = normalize_pdf(path)
                out.text_chunks.extend(tc)
                out.images.extend(imgs)
            elif f.mime.startswith("image/"):
                out.images.append(path.read_bytes())
            elif f.mime in ("text/plain", "text/markdown"):
                out.text_chunks.append(load_text(path))
    return out
```

Tests cover:
- No files → empty `PreparedInput`
- Normalize mode: a synthetic PDF produces text_chunks + images
- Native mode: a PDF goes into `files` (not text_chunks); images and txt go into both legacy and `files`

---

## Task 5: Filename sanitization helper

**Files:**
- Create: `knights/files/sanitize.py`
- Create: `tests/test_files_sanitize.py`

```python
from __future__ import annotations
import re
import unicodedata


_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_filename(name: str, *, max_len: int = 100) -> str:
    """Strip path separators, normalize unicode, replace unsafe chars with `_`,
    bound to max_len. Preserves the extension."""
    nfkc = unicodedata.normalize("NFKC", name)
    base = nfkc.replace("/", "_").replace("\\", "_").split("/")[-1].split("\\")[-1]
    sanitized = _SAFE_RE.sub("_", base) or "file"
    if len(sanitized) > max_len:
        # Preserve last suffix
        if "." in sanitized:
            head, _, tail = sanitized.rpartition(".")
            keep_tail = tail[:8]
            head = head[: max_len - len(keep_tail) - 1]
            sanitized = f"{head}.{keep_tail}"
        else:
            sanitized = sanitized[:max_len]
    return sanitized
```

Tests:
- `../../etc/passwd` → `etc_passwd`
- `evil; rm -rf /.pdf` → `evil__rm_-rf__.pdf`
- Unicode normalization — `café.png` and `café.png` end up the same after NFKC + char-replacement
- Long names truncated, extension preserved

---

## Task 6: Form upload + multipart route

**Files:**
- Modify: `knights/web/templates/home.html` — `<form enctype="multipart/form-data">`, file input, normalize/native radio
- Modify: `knights/web/app.py` — `run_council` route accepts `files: list[UploadFile]` + `normalize_mode: str`
- Modify: `knights/web/runner.py` — `run_session` reads `mode` from `session.normalize_mode`, calls `prepare_inputs`, threads `prepared` into all provider calls
- Modify: `knights/web/templates/session.html` — render attached file names
- Create: `tests/test_web_upload.py`

Upload flow on POST `/api/council/run`:

1. Validate per-file size (≤ 50 MB) + total (≤ 200 MB) → reject 400 with friendly message.
2. Sanitize each filename via `sanitize_filename`. Dedupe by appending `-2`, `-3`, ... if collisions exist within the same session.
3. Create `data/uploads/<session-id>/` (mkdir parents=True).
4. Write each file to that directory.
5. Insert `session_files` row per file (mime guessed via `mimetypes.guess_type`).
6. Set `session.normalize_mode` based on the form radio (`"normalize"` or `"native"`).
7. Continue with the existing background `run_session` call.

Tests cover:
- One small file uploaded → row appears in `session_files`, file on disk
- Form rejects files > 50 MB with 400
- Form rejects total > 200 MB
- Session detail page lists the uploaded files

---

## Task 7: Wire `prepare_inputs` into the runner

**Files:**
- Modify: `knights/web/runner.py` — `run_session` calls `prepare_inputs` once and passes the same `PreparedInput` into round 0 + every debate round
- Modify: `knights/council/orchestrator.py` — `run_first_opinion` and `run_debate_round` accept `prepared: PreparedInput` and forward to provider

Currently `run_first_opinion` is called with `prepared=PreparedInput()`. Change the runner to build a real one and pass it through.

`run_debate_round` already accepts a per-call `prepared` parameter — continue passing the same one.

Tests in `tests/test_orchestrator_debate.py` already exist; pass an empty `PreparedInput()` to keep them green.

---

## Task 8: Claude provider — image + PDF native support

**Files:**
- Modify: `knights/providers/claude.py`
- Modify: `tests/test_provider_claude.py` — add image + PDF test cases

Anthropic SDK accepts content blocks like:
```python
{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "..."}}
{"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "..."}}
```

In `ClaudeProvider.stream()`:

```python
import base64

content_blocks = []

# Native files (only present when mode == "native")
for f in prepared.files:
    if f.mime == "application/pdf":
        content_blocks.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.b64encode(f.data).decode(),
            },
        })
    elif f.mime.startswith("image/"):
        content_blocks.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": f.mime,
                "data": base64.b64encode(f.data).decode(),
            },
        })

# Normalize mode: text_chunks + images (PDF page renders + uploaded jpg/png)
if prepared.mode != "native":
    for img in prepared.images:
        content_blocks.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": base64.b64encode(img).decode(),
            },
        })

# Always: text chunks (extracted PDF text in normalize mode; txt/md uploads in either)
if prepared.text_chunks:
    joined = "\n\n".join(prepared.text_chunks)
    content_blocks.append({"type": "text", "text": joined})

# Finally the user's actual question
content_blocks.append({"type": "text", "text": user_text})
```

Tests:
- Mock the SDK; assert `messages[0].content` contains image + document blocks when files are attached in native mode
- Assert text_chunks are sent as a text block before user_text in normalize mode

---

## Task 9: OpenAI provider — native image; PDF normalize-fallback

**Files:**
- Modify: `knights/providers/openai.py`
- Modify: `tests/test_provider_openai.py`

OpenAI Chat Completions image format (data URL):

```python
{"role": "user", "content": [
    {"type": "text", "text": user_text},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}},
]}
```

In `OpenAIProvider.stream()`:

```python
import base64

content: list[dict] = []

# Add text first if there are text chunks (normalize mode or txt uploads)
if prepared.text_chunks:
    content.append({"type": "text", "text": "\n\n".join(prepared.text_chunks)})

# Native PDFs: not supported via Chat Completions inline. Fall back to
# normalize for PDFs even in native mode.
if prepared.mode == "native":
    pdf_files = [f for f in prepared.files if f.mime == "application/pdf"]
    if pdf_files:
        # Soft-fallback: normalize the PDF locally and include text+pages.
        from knights.files.normalize import normalize_pdf
        # Note: we don't have the path; the file is already in memory.
        # For Slice 5 simplicity, accept the cost of writing+normalizing.
        # In production, plumb a tmpdir-backed Path through PreparedFile.
        # For now: log a warning and skip native PDF handling for OpenAI.
        # Tests assert the warning is emitted.
        ...

# Native images: data URL
for f in prepared.files:
    if f.mime.startswith("image/"):
        b64 = base64.b64encode(f.data).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:{f.mime};base64,{b64}"}})

# Normalize mode page-renders → image_url
if prepared.mode != "native":
    for img in prepared.images:
        b64 = base64.b64encode(img).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

# User text last
content.append({"type": "text", "text": user_text})
```

For Slice 5 we accept the simplification: **OpenAI in native mode + PDF → log a warning ("OpenAI native PDF requires Files API; defer to Slice 6") and skip the PDF**. Tests verify the warning fires and other content (images, user text) is still sent.

---

## Task 10: Gemini provider — image + PDF native

**Files:**
- Modify: `knights/providers/gemini.py`
- Modify: `tests/test_provider_gemini.py`

google-genai SDK accepts inline-data parts:

```python
from google.genai import types as gtypes

contents = [
    user_text,
    gtypes.Part.from_bytes(data=img_bytes, mime_type="image/png"),
    gtypes.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
]
```

Adjust the SDK call in `GeminiProvider.stream()` to assemble these. Tests use a fake client and assert the `contents` list contains the right shapes.

---

## Task 11: Grok provider — inherit OpenAI; PDF skip in native mode

**Files:**
- Modify: `knights/providers/grok.py`
- Modify: `tests/test_provider_grok.py`

Grok inherits OpenAIProvider so most logic is shared. Override `stream()` only if Grok's PDF native handling differs — for v1, log a clearer warning ("xAI does not support native PDF; skipping").

---

## Task 12: Pre-flight size guard

**Files:**
- Modify: `knights/web/app.py` — apply size limits at the upload endpoint

```python
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_SESSION_BYTES = 200 * 1024 * 1024

# In run_council:
total = 0
for f in files:
    contents = await f.read()
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(400, f"File {f.filename!r} exceeds 50 MB")
    total += len(contents)
    if total > MAX_SESSION_BYTES:
        raise HTTPException(400, "Total upload exceeds 200 MB")
```

Tests cover both rejections.

---

## Task 13: End-to-end + boot check

**Files:**
- Create: `tests/test_files_e2e.py` — integration test with a real synthetic PDF, FakeProviders, normalize+native modes both work end-to-end (POST upload → run → providers receive expected content)
- Manual: boot the server, attach a small file, hit submit

---

## Slice 5 acceptance criteria

- [ ] `pytest -v` passes (target: ~175–185 depending on edge cases).
- [ ] Server boots, home form has file input and normalize/native radio.
- [ ] Uploading a small PDF and submitting → file persists in `data/uploads/<id>/`, session_files row exists, page lists the filename.
- [ ] Normalize mode: every provider receives `text_chunks` and `images` derived from the PDF.
- [ ] Native mode: Claude and Gemini receive the PDF natively; OpenAI/Grok log a warning and skip the PDF.
- [ ] Files > 50 MB rejected; total > 200 MB rejected.
- [ ] Existing 157 tests still pass with `prepared=PreparedInput()` defaults.

---

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- After each task: `.venv/bin/python -m pytest -v` to confirm no regressions.
- Test PDFs/images are created on the fly via PyMuPDF in tmp_path — never check binaries into the repo.
- The provider `stream()` calls are getting longer; consider extracting helpers (`_build_content_blocks(prepared, user_text)`) per provider. Refactor opportunistically — don't block tasks on it.
- Filename sanitization is the **only** defense against directory traversal in upload paths. Test the regression cases explicitly.

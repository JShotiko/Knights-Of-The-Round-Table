from __future__ import annotations
import logging
from pathlib import Path

from knights.files.normalize import normalize_pdf, load_text
from knights.files.passthrough import load_native
from knights.files.docx_parser import docx_to_text
from knights.files.html_parser import html_to_text
from knights.providers.base import PreparedInput
from knights.storage.db import Database

log = logging.getLogger(__name__)

# Office mimes we want to treat as text-extractable. Kept as a constant so the
# upload handler and tests can reuse it.
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
HTML_MIME = "text/html"
TEXT_MIMES = {"text/plain", "text/markdown"}
# Claude rejects requests with more than 100 images; every provider gets the
# same images, so cap them once here.
MAX_IMAGES_PER_REQUEST = 100


def prepare_inputs(*, session_id: str, db: Database, mode: str) -> PreparedInput:
    """Build a PreparedInput from a session's uploaded files.

    mode == "normalize": every PDF is rendered to text + page-PNGs locally.
    Every provider receives the same text_chunks + images.

    mode == "native": file bytes go into PreparedInput.files for native provider
    handling. Images and text uploads are ALSO in the legacy fields so providers
    that don't yet handle native files still receive them.
    """
    if mode not in ("normalize", "native"):
        raise ValueError(f"Unknown mode: {mode!r}")

    files = db.list_session_files(session_id)
    out = PreparedInput(mode=mode)

    for f in files:
        path = Path(f.path)
        if not path.exists():
            log.warning("Skipping missing upload: %s (path=%s)", f.original_name, f.path)
            continue
        if mode == "native":
            out.files.append(load_native(path, f.original_name, f.mime))
            if f.mime.startswith("image/"):
                out.images.append((path.read_bytes(), f.mime))
            elif f.mime in TEXT_MIMES:
                out.text_chunks.append(load_text(path))
            elif f.mime == DOCX_MIME:
                # No provider has native .docx ingest — fall back to extracted
                # text even in native mode so the bytes don't get sent as
                # opaque blobs the provider can't read.
                try:
                    out.text_chunks.append(docx_to_text(path))
                except ValueError as e:
                    log.warning("Skipping unreadable DOCX: %s", e)
            elif f.mime == HTML_MIME:
                out.text_chunks.append(html_to_text(path))
            # PDFs: bytes are in out.files only; provider decides what to do.
        else:  # normalize
            if f.mime == "application/pdf":
                try:
                    tc, imgs = normalize_pdf(path)
                except ValueError as e:
                    log.warning("Skipping unreadable PDF: %s", e)
                    continue
                out.text_chunks.extend(tc)
                out.images.extend((img, "image/png") for img in imgs)
            elif f.mime.startswith("image/"):
                out.images.append((path.read_bytes(), f.mime))
            elif f.mime in TEXT_MIMES:
                out.text_chunks.append(load_text(path))
            elif f.mime == DOCX_MIME:
                try:
                    out.text_chunks.append(docx_to_text(path))
                except ValueError as e:
                    log.warning("Skipping unreadable DOCX: %s", e)
            elif f.mime == HTML_MIME:
                out.text_chunks.append(html_to_text(path))
    if len(out.images) > MAX_IMAGES_PER_REQUEST:
        log.warning(
            "Session %s: sending the first %d of %d images to members",
            session_id, MAX_IMAGES_PER_REQUEST, len(out.images),
        )
        del out.images[MAX_IMAGES_PER_REQUEST:]
    return out

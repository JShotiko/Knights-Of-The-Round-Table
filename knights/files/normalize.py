from __future__ import annotations
from pathlib import Path

import logging

import fitz  # pymupdf

log = logging.getLogger(__name__)

_DPI = 150
# Each rendered page becomes an image in every member's prompt and one vision
# call, so a 400-page PDF would cost 400 renders and calls per session.
MAX_PDF_PAGE_IMAGES = 20


def normalize_pdf(path: Path) -> tuple[list[str], list[bytes]]:
    """Extract text from every page and render the first MAX_PDF_PAGE_IMAGES
    pages as PNG bytes at _DPI dpi.

    Returns (text_chunks, page_images); page_images[i] is page i + 1.

    Raises:
        ValueError: if the PDF is encrypted, password-protected, or malformed.
    """
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise ValueError(f"Could not open PDF {path.name!r}: {e}") from e
    try:
        if doc.is_encrypted and doc.needs_pass:
            raise ValueError(f"PDF {path.name!r} is password-protected")
        text_chunks: list[str] = []
        page_images: list[bytes] = []
        for page in doc:
            text_chunks.append(page.get_text())
            if len(page_images) < MAX_PDF_PAGE_IMAGES:
                page_images.append(page.get_pixmap(dpi=_DPI).tobytes(output="png"))
        if doc.page_count > MAX_PDF_PAGE_IMAGES:
            log.warning(
                "PDF %s: rendered the first %d of %d pages as images (text kept for all)",
                path.name, MAX_PDF_PAGE_IMAGES, doc.page_count,
            )
        return text_chunks, page_images
    finally:
        doc.close()


def load_image(path: Path) -> bytes:
    """Load a jpg/png as raw bytes."""
    return path.read_bytes()


def load_text(path: Path) -> str:
    """Load a text file with permissive decoding (replace bad bytes)."""
    return path.read_text(errors="replace")

from __future__ import annotations
from pathlib import Path

import fitz  # pymupdf


_DPI = 150


def normalize_pdf(path: Path) -> tuple[list[str], list[bytes]]:
    """Extract text per page + render each page as PNG bytes at _DPI dpi.

    Returns (text_chunks, page_images), aligned by page index.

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
            pix = page.get_pixmap(dpi=_DPI)
            page_images.append(pix.tobytes(output="png"))
        return text_chunks, page_images
    finally:
        doc.close()


def load_image(path: Path) -> bytes:
    """Load a jpg/png as raw bytes."""
    return path.read_bytes()


def load_text(path: Path) -> str:
    """Load a text file with permissive decoding (replace bad bytes)."""
    return path.read_text(errors="replace")

"""Extract readable text from a .docx upload. We keep this in a dedicated
module (rather than `docx.py`) so it doesn't shadow the `python-docx` package
import name."""
from __future__ import annotations
from pathlib import Path


def docx_to_text(path: Path) -> str:
    """Read paragraphs + table cells from a .docx file and return them as a
    plain-text string, paragraphs separated by blank lines.

    Raises ValueError when the file isn't a valid .docx (corrupt zip,
    password-protected, etc.) — caller should log + skip the file.
    """
    try:
        from docx import Document  # python-docx
    except ImportError as e:
        raise ValueError(
            "python-docx is not installed; cannot read .docx uploads"
        ) from e
    try:
        doc = Document(str(path))
    except Exception as e:
        raise ValueError(f"Could not open DOCX {path.name!r}: {e}") from e

    parts: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)

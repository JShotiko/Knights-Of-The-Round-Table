"""docx_to_text — extract paragraphs + table cells from a .docx upload."""
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")  # skip if python-docx isn't installed

from knights.files.docx_parser import docx_to_text


def build_docx(path: Path, *paragraphs: str) -> Path:
    doc = docx.Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    doc.save(str(path))
    return path


def test_extracts_paragraphs(tmp_path: Path) -> None:
    p = build_docx(tmp_path / "a.docx", "First paragraph.", "", "Second one.")
    text = docx_to_text(p)
    assert "First paragraph." in text
    assert "Second one." in text


def test_extracts_table_cells(tmp_path: Path) -> None:
    """Tables get flattened to pipe-separated rows so the council still sees
    tabular content as text."""
    p = tmp_path / "with_table.docx"
    doc = docx.Document()
    doc.add_paragraph("Intro.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Score"
    table.cell(1, 0).text = "Alice"
    table.cell(1, 1).text = "95"
    doc.save(str(p))

    text = docx_to_text(p)
    assert "Intro." in text
    assert "Name | Score" in text
    assert "Alice | 95" in text


def test_raises_on_corrupt_file(tmp_path: Path) -> None:
    bad = tmp_path / "broken.docx"
    bad.write_bytes(b"not a real docx")
    with pytest.raises(ValueError, match="Could not open DOCX"):
        docx_to_text(bad)

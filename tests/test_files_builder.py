import pytest
from pathlib import Path
import fitz
from knights.files.builder import prepare_inputs
from knights.storage.db import Database, Session, SessionFile


def _make_pdf(path: Path, text: str = "PDF content") -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=14)
    doc.save(str(path))
    doc.close()


def _setup_session(tmp_path: Path) -> tuple[Database, str, Path]:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    uploads = tmp_path / "uploads" / s.id
    uploads.mkdir(parents=True)
    return db, s.id, uploads


def test_prepare_inputs_no_files(tmp_path: Path) -> None:
    db, sid, _ = _setup_session(tmp_path)
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    assert p.mode == "normalize"
    assert p.text_chunks == []
    assert p.images == []
    assert p.files == []


def test_prepare_inputs_normalize_pdf(tmp_path: Path) -> None:
    db, sid, uploads = _setup_session(tmp_path)
    pdf = uploads / "doc.pdf"
    _make_pdf(pdf, "Hello council")
    db.save_session_file(SessionFile(
        session_id=sid, filename="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", size_bytes=pdf.stat().st_size, path=str(pdf),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    assert p.mode == "normalize"
    assert any("Hello council" in t for t in p.text_chunks)
    assert len(p.images) == 1
    assert p.images[0][0].startswith(b"\x89PNG")
    assert p.images[0][1] == "image/png"
    assert p.files == []


def test_prepare_inputs_native_pdf(tmp_path: Path) -> None:
    db, sid, uploads = _setup_session(tmp_path)
    pdf = uploads / "doc.pdf"
    _make_pdf(pdf, "ignored in native mode")
    db.save_session_file(SessionFile(
        session_id=sid, filename="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", size_bytes=pdf.stat().st_size, path=str(pdf),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="native")
    assert p.mode == "native"
    assert p.text_chunks == []   # PDFs are NOT pre-extracted in native mode
    assert p.images == []
    assert len(p.files) == 1
    assert p.files[0].mime == "application/pdf"
    assert p.files[0].data.startswith(b"%PDF")


def test_prepare_inputs_native_image_double_population(tmp_path: Path) -> None:
    """Images in native mode populate BOTH `files` and the legacy `images` list."""
    db, sid, uploads = _setup_session(tmp_path)
    img = uploads / "pic.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nFAKE")
    db.save_session_file(SessionFile(
        session_id=sid, filename="pic.png", original_name="pic.png",
        mime="image/png", size_bytes=img.stat().st_size, path=str(img),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="native")
    assert len(p.files) == 1
    assert len(p.images) == 1
    assert p.images[0][0].startswith(b"\x89PNG")
    assert p.images[0][1] == "image/png"


def test_prepare_inputs_text_uploads(tmp_path: Path) -> None:
    db, sid, uploads = _setup_session(tmp_path)
    md = uploads / "notes.md"
    md.write_text("# Notes\n\nSome content.")
    db.save_session_file(SessionFile(
        session_id=sid, filename="notes.md", original_name="notes.md",
        mime="text/markdown", size_bytes=md.stat().st_size, path=str(md),
    ))
    # Both modes should put text content into text_chunks
    for mode in ("normalize", "native"):
        p = prepare_inputs(session_id=sid, db=db, mode=mode)
        assert any("# Notes" in t for t in p.text_chunks), f"mode={mode}"


def test_prepare_inputs_invalid_mode_raises(tmp_path: Path) -> None:
    db, sid, _ = _setup_session(tmp_path)
    with pytest.raises(ValueError):
        prepare_inputs(session_id=sid, db=db, mode="bogus")


def test_prepare_inputs_missing_file_silently_skipped(tmp_path: Path) -> None:
    """If the upload row references a path that no longer exists, skip it."""
    db, sid, uploads = _setup_session(tmp_path)
    db.save_session_file(SessionFile(
        session_id=sid, filename="ghost.pdf", original_name="ghost.pdf",
        mime="application/pdf", size_bytes=100, path=str(uploads / "ghost.pdf"),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    assert p.text_chunks == []
    assert p.files == []


def test_prepare_inputs_skips_unreadable_pdf_and_continues(tmp_path: Path, caplog) -> None:
    """A corrupt PDF in a session should not abort the whole prepare; other
    files should still be processed."""
    import logging
    db, sid, uploads = _setup_session(tmp_path)
    # Good PDF
    good = uploads / "good.pdf"
    _make_pdf(good, "Good content")
    db.save_session_file(SessionFile(
        session_id=sid, filename="good.pdf", original_name="good.pdf",
        mime="application/pdf", size_bytes=good.stat().st_size, path=str(good),
    ))
    # Bad "PDF"
    bad = uploads / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    db.save_session_file(SessionFile(
        session_id=sid, filename="bad.pdf", original_name="bad.pdf",
        mime="application/pdf", size_bytes=bad.stat().st_size, path=str(bad),
    ))
    with caplog.at_level(logging.WARNING):
        p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    # Good content reaches the prepared input
    assert any("Good content" in t for t in p.text_chunks)
    # Warning emitted for the bad file
    assert any("bad.pdf" in r.message for r in caplog.records)


def test_prepare_inputs_preserves_jpeg_mime_in_normalize_mode(tmp_path: Path) -> None:
    """A JPEG upload should appear as ('image/jpeg', bytes) in prepared.images,
    not be coerced to image/png."""
    db, sid, uploads = _setup_session(tmp_path)
    jpg = uploads / "photo.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0fake_jpeg")
    db.save_session_file(SessionFile(
        session_id=sid, filename="photo.jpg", original_name="photo.jpg",
        mime="image/jpeg", size_bytes=jpg.stat().st_size, path=str(jpg),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    assert len(p.images) == 1
    img_bytes, img_mime = p.images[0]
    assert img_mime == "image/jpeg"
    assert img_bytes.startswith(b"\xff\xd8\xff")


def _make_docx(path: Path, *paragraphs: str) -> None:
    import docx
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    d.save(str(path))


def test_prepare_inputs_normalize_docx(tmp_path: Path) -> None:
    """A .docx upload becomes text_chunks in both modes — no provider does
    native .docx ingest, so extracted text is the universal path."""
    db, sid, uploads = _setup_session(tmp_path)
    docx_path = uploads / "spec.docx"
    _make_docx(docx_path, "Council debate spec", "Item one.")
    from knights.files.builder import DOCX_MIME
    db.save_session_file(SessionFile(
        session_id=sid, filename="spec.docx", original_name="spec.docx",
        mime=DOCX_MIME, size_bytes=docx_path.stat().st_size, path=str(docx_path),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    joined = "\n".join(p.text_chunks)
    assert "Council debate spec" in joined
    assert "Item one." in joined
    assert p.images == []


def test_prepare_inputs_normalize_html(tmp_path: Path) -> None:
    db, sid, uploads = _setup_session(tmp_path)
    html_path = uploads / "page.html"
    html_path.write_text(
        "<html><head><script>x()</script></head>"
        "<body><h1>Heading</h1><p>Body text.</p></body></html>"
    )
    db.save_session_file(SessionFile(
        session_id=sid, filename="page.html", original_name="page.html",
        mime="text/html", size_bytes=html_path.stat().st_size, path=str(html_path),
    ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    joined = "\n".join(p.text_chunks)
    assert "Heading" in joined
    assert "Body text." in joined
    assert "x()" not in joined  # script body stripped


def test_prepare_inputs_caps_images_per_request(tmp_path: Path, monkeypatch) -> None:
    import knights.files.builder as builder
    monkeypatch.setattr(builder, "MAX_IMAGES_PER_REQUEST", 2)
    db, sid, uploads = _setup_session(tmp_path)
    for i in range(3):
        img = uploads / f"p{i}.png"
        img.write_bytes(b"\x89PNG" + bytes([i]))
        db.save_session_file(SessionFile(
            session_id=sid, filename=img.name, original_name=img.name,
            mime="image/png", size_bytes=img.stat().st_size, path=str(img),
        ))
    p = prepare_inputs(session_id=sid, db=db, mode="normalize")
    assert [data[-1] for data, _ in p.images] == [0, 1]

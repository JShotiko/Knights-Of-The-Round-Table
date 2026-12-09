from pathlib import Path
import fitz
import pytest
from knights.files.normalize import normalize_pdf, load_image, load_text


def _make_pdf(path: Path, page_texts: list[str]) -> None:
    doc = fitz.open()
    for text in page_texts:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=14)
    doc.save(str(path))
    doc.close()


def test_normalize_pdf_extracts_text_and_images(tmp_path: Path) -> None:
    p = tmp_path / "test.pdf"
    _make_pdf(p, ["Hello world", "Second page"])
    text_chunks, images = normalize_pdf(p)
    assert len(text_chunks) == 2
    assert len(images) == 2
    assert "Hello world" in text_chunks[0]
    assert "Second page" in text_chunks[1]
    # Each image is a PNG (PNG signature: 89 50 4E 47 0D 0A 1A 0A)
    for img in images:
        assert img.startswith(b"\x89PNG\r\n\x1a\n")


def test_normalize_pdf_single_page(tmp_path: Path) -> None:
    p = tmp_path / "single.pdf"
    _make_pdf(p, ["Just one page"])
    text_chunks, images = normalize_pdf(p)
    assert len(text_chunks) == 1
    assert len(images) == 1


def test_normalize_pdf_empty_pdf(tmp_path: Path) -> None:
    """A PDF with one empty page still yields 1 chunk + 1 image."""
    p = tmp_path / "empty.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(p))
    doc.close()
    text_chunks, images = normalize_pdf(p)
    assert len(text_chunks) == 1
    assert text_chunks[0].strip() == ""
    assert len(images) == 1
    assert images[0].startswith(b"\x89PNG")


def test_load_image_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "image.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\nfakecontent")
    assert load_image(p).startswith(b"\x89PNG")


def test_load_text_replaces_bad_bytes(tmp_path: Path) -> None:
    p = tmp_path / "bad.txt"
    # café in latin-1, which is not valid UTF-8 → 'caf\xe9'
    p.write_bytes(b"caf\xe9")
    text = load_text(p)
    # 'errors=replace' substitutes U+FFFD for the invalid byte
    assert "caf" in text
    assert "�" in text


def test_normalize_pdf_raises_for_garbage(tmp_path: Path) -> None:
    """Bytes that aren't a valid PDF should raise ValueError, not a cryptic SDK error."""
    p = tmp_path / "not_a_pdf.pdf"
    p.write_bytes(b"this is not a pdf at all")
    with pytest.raises(ValueError) as exc:
        normalize_pdf(p)
    assert "not_a_pdf.pdf" in str(exc.value)


def test_normalize_pdf_raises_for_encrypted_pdf(tmp_path: Path) -> None:
    """Password-protected PDFs raise ValueError mentioning the filename."""
    p = tmp_path / "encrypted.pdf"
    doc = fitz.open()
    doc.new_page()
    # Save with owner+user password; PyMuPDF requires permissions argument as int.
    doc.save(
        str(p),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
        permissions=fitz.PDF_PERM_PRINT,
    )
    doc.close()
    with pytest.raises(ValueError) as exc:
        normalize_pdf(p)
    assert "encrypted.pdf" in str(exc.value) or "password" in str(exc.value).lower()


def test_normalize_pdf_caps_rendered_pages(tmp_path: Path) -> None:
    """Text from every page, images only for the first MAX_PDF_PAGE_IMAGES."""
    from knights.files.normalize import MAX_PDF_PAGE_IMAGES
    pdf = tmp_path / "long.pdf"
    _make_pdf(pdf, [f"Page {i}" for i in range(MAX_PDF_PAGE_IMAGES + 5)])
    texts, images = normalize_pdf(pdf)
    assert len(texts) == MAX_PDF_PAGE_IMAGES + 5
    assert len(images) == MAX_PDF_PAGE_IMAGES

from pathlib import Path
from knights.files.passthrough import PreparedFile, load_native


def test_load_native_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "doc.pdf"
    payload = b"%PDF-1.4 fake bytes"
    p.write_bytes(payload)
    pf = load_native(p, "Original Name.pdf", "application/pdf")
    assert pf.name == "doc.pdf"
    assert pf.original_name == "Original Name.pdf"
    assert pf.mime == "application/pdf"
    assert pf.data == payload


def test_load_native_with_image(tmp_path: Path) -> None:
    p = tmp_path / "img.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    pf = load_native(p, "img.png", "image/png")
    assert pf.data.startswith(b"\x89PNG")
    assert pf.mime == "image/png"

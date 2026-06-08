"""html_to_text — extract visible text from .html uploads while stripping
<script>/<style>/<noscript> content, with paragraph breaks preserved."""
from pathlib import Path

from knights.files.html_parser import html_to_text


def write(tmp_path: Path, name: str, html: str) -> Path:
    p = tmp_path / name
    p.write_text(html)
    return p


def test_extracts_visible_text(tmp_path: Path) -> None:
    p = write(tmp_path, "a.html",
        "<html><body><h1>Title</h1><p>Hello world.</p></body></html>")
    text = html_to_text(p)
    assert "Title" in text
    assert "Hello world." in text


def test_drops_script_and_style(tmp_path: Path) -> None:
    p = write(tmp_path, "b.html", """
        <html>
          <head>
            <style>body { color: red; }</style>
            <script>alert('x')</script>
          </head>
          <body><p>Real content</p></body>
        </html>
    """)
    text = html_to_text(p)
    assert "Real content" in text
    assert "alert" not in text
    assert "color: red" not in text


def test_preserves_paragraph_breaks(tmp_path: Path) -> None:
    """Two consecutive <p> blocks should produce two paragraphs in the
    extracted text, not a single run-on line."""
    p = write(tmp_path, "c.html",
        "<html><body><p>First.</p><p>Second.</p></body></html>")
    text = html_to_text(p)
    assert "First." in text
    assert "Second." in text
    # Some whitespace between them, not directly concatenated.
    assert "First.Second." not in text


def test_collapses_internal_whitespace(tmp_path: Path) -> None:
    p = write(tmp_path, "d.html",
        "<html><body><p>Lots   of    spaces</p></body></html>")
    text = html_to_text(p)
    assert "Lots of spaces" in text

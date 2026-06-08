"""Extract readable text from an .html upload using only stdlib (no extra
deps). Strips <script>/<style>/<noscript> blocks so we don't feed code or
CSS to the council. Preserves paragraph breaks via block-element newlines."""
from __future__ import annotations
import re
from html.parser import HTMLParser
from pathlib import Path

# Tags that should trigger a newline in the extracted text (so paragraphs
# don't run together when their inline whitespace is stripped).
_BLOCK_TAGS = {
    "p", "br", "div", "section", "article", "header", "footer", "main",
    "aside", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "pre", "table", "thead", "tbody",
}

# Tags whose body content should be discarded entirely.
_SKIP_TAGS = {"script", "style", "noscript", "template", "head"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, _attrs: list) -> None:
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth == 0 and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
            return
        if self.skip_depth == 0 and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth == 0:
            self.parts.append(data)


def html_to_text(path: Path) -> str:
    """Read an .html file and return its visible text, paragraph-broken."""
    raw = path.read_text(errors="replace")
    parser = _TextExtractor()
    parser.feed(raw)
    parser.close()
    text = "".join(parser.parts)
    # Collapse repeated whitespace; preserve paragraph breaks (blank lines).
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()

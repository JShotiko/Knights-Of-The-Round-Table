from __future__ import annotations
import re
import unicodedata


_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")
_RUNS_RE = re.compile(r"_{2,}")


def sanitize_filename(name: str, *, max_len: int = 100) -> str:
    """Defang an uploaded filename for safe filesystem storage.

    Strategy:
      1. Unicode-normalize (NFKC).
      2. Take basename (drop everything before the last `/` or `\\`).
      3. Strip leading dots (defends against `..`, `.hidden`).
      4. Replace any char outside [A-Za-z0-9._-] with `_`.
      5. Truncate to max_len, preserving the last extension.

    Empty results fall back to `"file"`.
    """
    nfkc = unicodedata.normalize("NFKC", name)
    # Treat both POSIX and Windows separators uniformly, then take basename.
    basename = nfkc.replace("\\", "/").split("/")[-1]
    # Strip leading dots so `..` becomes empty (→ "file"), `.hidden` → `hidden`.
    basename = basename.lstrip(".")
    if not basename:
        basename = "file"
    sanitized = _SAFE_RE.sub("_", basename)
    sanitized = _RUNS_RE.sub("_", sanitized)
    if len(sanitized) > max_len:
        if "." in sanitized:
            head, _, tail = sanitized.rpartition(".")
            keep_tail = tail[:8]
            head = head[: max_len - len(keep_tail) - 1]
            sanitized = f"{head}.{keep_tail}"
        else:
            sanitized = sanitized[:max_len]
    return sanitized

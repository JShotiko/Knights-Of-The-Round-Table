from knights.files.sanitize import sanitize_filename


def test_basename_strips_path_traversal() -> None:
    """Path traversal segments are dropped via basename + lstrip('.')."""
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("/absolute/path.pdf") == "path.pdf"
    assert sanitize_filename("..\\..\\windows\\file.exe") == "file.exe"
    assert sanitize_filename("..") == "file"


def test_replaces_unsafe_chars_with_underscore() -> None:
    # Consecutive unsafe chars collapse into a single _ — keeps output readable
    # and avoids ugly `__2f__2f` runs when the input had escaped path separators.
    assert sanitize_filename("evil; rm -rf foo.pdf") == "evil_rm_-rf_foo.pdf"
    assert sanitize_filename("a&b<c>d.png") == "a_b_c_d.png"
    assert sanitize_filename("with spaces.txt") == "with_spaces.txt"


def test_preserves_safe_chars() -> None:
    assert sanitize_filename("claude-opus-4-7.json") == "claude-opus-4-7.json"
    assert sanitize_filename("model.v2.pdf") == "model.v2.pdf"
    assert sanitize_filename("file_name-123.png") == "file_name-123.png"


def test_unicode_normalized_and_non_ascii_replaced() -> None:
    assert sanitize_filename("café.png") == "caf_.png"
    # Composed and decomposed forms collapse to the same output.
    assert sanitize_filename("café.png") == sanitize_filename("café.png")


def test_empty_or_only_separators_falls_back_to_file() -> None:
    assert sanitize_filename("") == "file"
    assert sanitize_filename("///") == "file"
    assert sanitize_filename(".") == "file"
    assert sanitize_filename("...") == "file"


def test_unsafe_only_chars_replaced_to_underscores() -> None:
    """No path separators or leading dots — all chars are unsafe → collapsed to a single _."""
    assert sanitize_filename("???") == "_"


def test_max_len_truncation_preserves_extension() -> None:
    long = "a" * 200 + ".pdf"
    out = sanitize_filename(long, max_len=20)
    assert len(out) <= 20
    assert out.endswith(".pdf")


def test_max_len_truncation_no_extension() -> None:
    long = "a" * 200
    out = sanitize_filename(long, max_len=15)
    assert len(out) == 15
    assert out == "a" * 15


def test_does_not_introduce_path_separators() -> None:
    assert "/" not in sanitize_filename("evil/name.pdf")
    assert "\\" not in sanitize_filename("evil\\name.pdf")

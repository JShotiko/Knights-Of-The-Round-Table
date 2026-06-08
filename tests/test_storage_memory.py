from pathlib import Path
from knights.storage.memory import load_memory, save_memory


def test_load_memory_missing_file_returns_empty(tmp_path: Path) -> None:
    assert load_memory(tmp_path / "nope.md") == ""


def test_save_load_round_trip(tmp_path: Path) -> None:
    p = tmp_path / "memory.md"
    text = "# Notes\n\n- User prefers Python\n- Works in security\n"
    save_memory(p, text)
    assert load_memory(p) == text


def test_save_memory_atomic(tmp_path: Path) -> None:
    """No .tmp file left behind after a successful save."""
    p = tmp_path / "memory.md"
    save_memory(p, "first")
    save_memory(p, "second")
    siblings = list(tmp_path.iterdir())
    assert all(not str(f).endswith(".tmp") for f in siblings)
    assert load_memory(p) == "second"


def test_save_memory_creates_parent_dirs(tmp_path: Path) -> None:
    p = tmp_path / "subdir" / "memory.md"
    save_memory(p, "x")
    assert p.exists()


def test_load_memory_handles_bad_bytes(tmp_path: Path) -> None:
    """A manually-edited file with non-UTF-8 bytes should not crash the runner."""
    p = tmp_path / "memory.md"
    p.write_bytes(b"caf\xe9 user")
    text = load_memory(p)
    assert "caf" in text
    assert "user" in text


def test_memory_injected_into_system_prompt(tmp_path: Path) -> None:
    """Sanity: the prompts module honors a non-empty memory string."""
    from knights.council.prompts import build_system_prompt
    p = tmp_path / "memory.md"
    save_memory(p, "- User loves Vim")
    prompt = build_system_prompt(memory=load_memory(p))
    assert "User loves Vim" in prompt

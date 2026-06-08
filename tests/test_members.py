from knights.council.members import assign_member_ids


def test_assign_member_ids_is_one_indexed_and_stable() -> None:
    mapping = assign_member_ids(["claude-opus-4-7", "gpt-5", "gemini-2.5-pro"])
    assert mapping == {"m1": "claude-opus-4-7", "m2": "gpt-5", "m3": "gemini-2.5-pro"}


def test_assign_member_ids_preserves_input_order() -> None:
    a = assign_member_ids(["a", "b"])
    b = assign_member_ids(["b", "a"])
    assert a["m1"] == "a"
    assert b["m1"] == "b"


def test_assign_member_ids_empty_returns_empty() -> None:
    assert assign_member_ids([]) == {}

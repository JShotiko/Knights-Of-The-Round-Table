from knights.council.stagnation import has_stagnated


def test_identical_positions_are_stagnated() -> None:
    cur = {"m1": "We should use Postgres", "m2": "Use Postgres for relational data"}
    prev = {"m1": "We should use Postgres", "m2": "Use Postgres for relational data"}
    assert has_stagnated(cur, prev) is True


def test_all_members_changed_not_stagnated() -> None:
    cur = {"m1": "Use Postgres", "m2": "Use Mongo"}
    prev = {"m1": "Use SQLite", "m2": "Use Redis"}
    assert has_stagnated(cur, prev) is False


def test_one_member_changed_not_stagnated() -> None:
    cur = {"m1": "Use Postgres", "m2": "Use Mongo"}
    prev = {"m1": "Use Postgres", "m2": "Use Redis"}
    assert has_stagnated(cur, prev) is False


def test_empty_dicts_not_stagnated() -> None:
    assert has_stagnated({}, {}) is False
    assert has_stagnated({"m1": "x"}, {}) is False
    assert has_stagnated({}, {"m1": "x"}) is False


def test_member_set_mismatch_not_stagnated() -> None:
    cur = {"m1": "x", "m2": "y"}
    prev = {"m1": "x"}
    assert has_stagnated(cur, prev) is False


def test_threshold_boundary() -> None:
    # "abcdefghij" vs "abcdefgxxx": ratio = 14/20 = 0.7
    assert has_stagnated({"m1": "abcdefghij"}, {"m1": "abcdefgxxx"}, threshold=0.92) is False
    assert has_stagnated({"m1": "abcdefghij"}, {"m1": "abcdefgxxx"}, threshold=0.5) is True


def test_minor_textual_drift_above_threshold() -> None:
    """Real-world stagnation case: same position, slight phrasing change."""
    cur = {"m1": "Use Postgres because of ACID and SQL."}
    prev = {"m1": "Use Postgres because of ACID, and SQL."}
    # SequenceMatcher ratio for these is well above 0.92.
    assert has_stagnated(cur, prev) is True


def test_none_position_treated_as_empty() -> None:
    cur = {"m1": ""}
    prev = {"m1": ""}
    # Both empty → SequenceMatcher returns 1.0; stagnated.
    assert has_stagnated(cur, prev) is True

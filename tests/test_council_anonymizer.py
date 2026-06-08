from knights.council.anonymizer import shuffle_labels, render_peer_context


def test_shuffle_labels_assigns_unique_labels() -> None:
    mapping = shuffle_labels(["m1", "m2", "m3"], seed=42)
    assert set(mapping.keys()) == {"m1", "m2", "m3"}
    assert set(mapping.values()) == {"A", "B", "C"}


def test_shuffle_labels_is_deterministic_with_seed() -> None:
    a = shuffle_labels(["m1", "m2", "m3"], seed=7)
    b = shuffle_labels(["m1", "m2", "m3"], seed=7)
    assert a == b
    c = shuffle_labels(["m1", "m2", "m3"], seed=8)
    # different seed should usually differ — but possibly identical for tiny lists.
    # Keep the assertion loose: just check c is a valid mapping.
    assert set(c.values()) == {"A", "B", "C"}


def test_shuffle_labels_empty_input() -> None:
    assert shuffle_labels([]) == {}


def test_render_peer_context_self_first_then_peers_by_label() -> None:
    label_map = {"m1": "B", "m2": "A", "m3": "C"}
    last = {
        "m1": {"position": "P1", "agree_with_consensus": True, "dissent_reason": "", "confidence": 7},
        "m2": {"position": "P2", "agree_with_consensus": False, "dissent_reason": "wrong", "confidence": 8},
        "m3": {"position": "P3", "agree_with_consensus": True, "dissent_reason": "", "confidence": 5},
    }
    out = render_peer_context(label_map=label_map, self_id="m1", last_contributions=last)
    lines = out.split("\n")
    assert lines[0].startswith("You: P1")
    # Peers sorted by label: A first (m2), then C (m3). m1 (B) is the self.
    assert "Member A: P2" in lines[1]
    assert 'dissent: "wrong"' in lines[1]
    assert "Member C: P3" in lines[2]


def test_render_peer_context_skips_members_without_contribution() -> None:
    label_map = {"m1": "A", "m2": "B"}
    last = {"m1": {"position": "P1", "agree_with_consensus": True, "dissent_reason": "", "confidence": 5}}
    out = render_peer_context(label_map=label_map, self_id="m1", last_contributions=last)
    # Only the You line; m2 has no contribution yet.
    assert "Member B" not in out
    assert out.startswith("You: P1")


def test_render_peer_context_self_missing_skips_you_line() -> None:
    label_map = {"m1": "A", "m2": "B"}
    last = {"m2": {"position": "P2", "agree_with_consensus": False, "dissent_reason": "", "confidence": 4}}
    out = render_peer_context(label_map=label_map, self_id="m1", last_contributions=last)
    assert "You:" not in out
    assert "Member B: P2" in out


def test_render_peer_context_includes_confidence_and_vote() -> None:
    label_map = {"m1": "A", "m2": "B"}
    last = {
        "m1": {"position": "P1", "agree_with_consensus": True, "dissent_reason": "", "confidence": 9},
        "m2": {"position": "P2", "agree_with_consensus": False, "dissent_reason": "", "confidence": 3},
    }
    out = render_peer_context(label_map=label_map, self_id="m1", last_contributions=last)
    assert "your last vote: agree" in out
    assert "confidence 9" in out
    assert "vote: disagree" in out
    assert "confidence 3" in out


def test_render_peer_context_no_prior_vote_shows_initial_answer() -> None:
    """confidence=None signals round-0 priming: omit misleading vote/confidence tail."""
    label_map = {"m1": "A", "m2": "B"}
    last = {
        "m1": {"position": "P1", "agree_with_consensus": False, "dissent_reason": "", "confidence": None},
        "m2": {"position": "P2", "agree_with_consensus": False, "dissent_reason": "", "confidence": None},
    }
    out = render_peer_context(label_map=label_map, self_id="m1", last_contributions=last)
    assert out.startswith("You: P1 (initial answer)")
    assert "Member B: P2 (initial answer)" in out
    assert "vote:" not in out
    assert "confidence" not in out

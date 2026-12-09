import pytest
from knights.council.parser import parse_contribution, ParsedContribution


def test_parse_fenced_json_block_happy_path() -> None:
    content = '''```json
{
  "position": "Use option A",
  "agree_with_consensus": true,
  "dissent_reason": null,
  "confidence": 8,
  "citations": ["Member A's claim X is right"],
  "pros": ["fastest", "best ecosystem", "most familiar"],
  "cons": ["learning curve for newcomers", "B has better tooling"]
}
```

This is my reasoning about why option A is best.'''
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "Use option A"
    assert p.agree_with_consensus is True
    assert p.dissent_reason == ""
    assert p.confidence == 8
    assert p.citations == ["Member A's claim X is right"]
    assert p.pros == ["fastest", "best ecosystem", "most familiar"]
    assert p.cons == ["learning curve for newcomers", "B has better tooling"]
    assert "reasoning about why option A" in p.free_text
    assert "```json" not in p.free_text


def test_parse_missing_pros_cons_defaults_to_empty_lists() -> None:
    """Models that don't emit pros/cons (older sessions, simpler models)
    should still parse cleanly; the new fields default to empty lists."""
    content = '```json\n{"position": "A", "agree_with_consensus": true, "confidence": 5, "citations": []}\n```'
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.pros == []
    assert p.cons == []


def test_parse_pros_cons_coerced_to_string_list() -> None:
    """Non-string entries are coerced to strings; non-list values (e.g. a
    scalar string) drop to [] rather than iterating characters."""
    content = '```json\n{"position": "A", "agree_with_consensus": true, "confidence": 5, "citations": [], "pros": [1, "x", null], "cons": "single string is not a list"}\n```'
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.pros == ["1", "x", "None"]
    # A scalar where a list was expected → []. Defends against iterating a
    # string into single chars.
    assert p.cons == []


def test_parse_bare_json_object_at_start() -> None:
    content = '{"position": "X", "agree_with_consensus": false, "dissent_reason": "wrong premise", "confidence": 6, "citations": []}\n\nReasoning here.'
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "X"
    assert p.agree_with_consensus is False
    assert p.dissent_reason == "wrong premise"
    assert p.confidence == 6
    assert p.citations == []
    assert "Reasoning here" in p.free_text


def test_parse_missing_block_returns_not_ok() -> None:
    content = "I think the answer is 42 but I forgot the JSON."
    p = parse_contribution(content)
    assert p.parse_ok is False
    assert p.dissent_reason == "parse_error"
    assert p.position == ""
    assert p.free_text == content


def test_parse_malformed_json_returns_not_ok() -> None:
    content = '''```json
{ "position": "X", broken json
```'''
    p = parse_contribution(content)
    assert p.parse_ok is False
    assert p.dissent_reason == "parse_error"
    assert p.free_text == content


def test_parse_handles_null_and_missing_fields() -> None:
    content = '''```json
{ "position": "Y", "agree_with_consensus": true, "dissent_reason": null }
```'''
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "Y"
    assert p.agree_with_consensus is True
    assert p.dissent_reason == ""
    assert p.confidence == 0
    assert p.citations == []


def test_parse_strips_block_from_free_text() -> None:
    content = '''Some preamble.
```json
{ "position": "Z", "agree_with_consensus": false, "dissent_reason": null, "confidence": 5, "citations": [] }
```
Trailing reasoning.'''
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert "```json" not in p.free_text
    assert "Some preamble." in p.free_text
    assert "Trailing reasoning." in p.free_text


def test_parse_coerces_string_position() -> None:
    """If position is mistakenly given as a number, coerce to str."""
    content = '''```json
{ "position": 42, "agree_with_consensus": false, "confidence": 3 }
```'''
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "42"


def test_parse_handles_nested_objects_in_json() -> None:
    """Bare regex with .*? would truncate at the first '}' inside a nested object."""
    content = '{"position": "use this", "agree_with_consensus": true, "dissent_reason": null, "confidence": 8, "citations": [], "meta": {"a": 1, "b": {"c": 2}}}\n\nReasoning.'
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "use this"
    assert "Reasoning" in p.free_text


def test_parse_handles_braces_inside_strings() -> None:
    """Braces inside JSON string values must not confuse the brace scanner."""
    content = '{"position": "use {x: 1} format", "agree_with_consensus": false, "dissent_reason": "had \\"{nested}\\" issue", "confidence": 6, "citations": []}\n\nReasoning.'
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "use {x: 1} format"
    assert p.dissent_reason == 'had "{nested}" issue'


def test_parse_fenced_json_with_nested_objects() -> None:
    content = '''```json
{
  "position": "X",
  "agree_with_consensus": true,
  "confidence": 7,
  "citations": [],
  "extra": {"deep": {"deeper": "ok"}}
}
```

Reasoning here.'''
    p = parse_contribution(content)
    assert p.parse_ok is True
    assert p.position == "X"
    assert "Reasoning here" in p.free_text


@pytest.mark.parametrize("raw, expected", [
    ("true", True), ("True", True), ("false", False), ("False", False),
    ("no", False), ("yes", False), (1, False), (True, True), (False, False),
])
def test_agree_flag_only_true_counts_as_agreement(raw, expected) -> None:
    """bool("false") is True in Python — a model that quotes the boolean must
    not be counted as agreeing (that can fake a consensus)."""
    import json
    payload = {"position": "X", "agree_with_consensus": raw, "confidence": 5}
    p = parse_contribution(f"```json\n{json.dumps(payload)}\n```")
    assert p.agree_with_consensus is expected


@pytest.mark.parametrize("raw, expected", [
    ("8/10", 0), ("eight", 0), ("7", 7), (7.6, 7), (None, 0), (99, 10), (-3, 0),
])
def test_confidence_bad_values_do_not_crash(raw, expected) -> None:
    import json
    payload = {"position": "X", "agree_with_consensus": True, "confidence": raw}
    p = parse_contribution(f"```json\n{json.dumps(payload)}\n```")
    assert p.parse_ok
    assert p.confidence == expected


@pytest.mark.parametrize("fence", ["```JSON\n", "```\n", "``` json\n", "```Json\n"])
def test_fence_variants_parse(fence) -> None:
    content = fence + '{"position": "Rust", "agree_with_consensus": true, "confidence": 8}\n```'
    p = parse_contribution(content)
    assert p.parse_ok
    assert p.position == "Rust"

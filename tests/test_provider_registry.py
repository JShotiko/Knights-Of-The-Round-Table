import pytest
from knights.providers import register_provider_factory, build_provider, FactoryNotRegistered
from knights.storage.pricing import ModelPrice


def test_registered_factory_is_called() -> None:
    called = {}

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]):
        called["model"] = model
        called["api_key"] = secrets.get("FAKE_KEY")
        return "INSTANCE"

    register_provider_factory("fakefamily", factory)
    result = build_provider("fakefamily", "model-x", {"FAKE_KEY": "abc"}, {})
    assert result == "INSTANCE"
    assert called == {"model": "model-x", "api_key": "abc"}


def test_unknown_family_raises() -> None:
    with pytest.raises(FactoryNotRegistered):
        build_provider("nope-not-registered", "x", {}, {})

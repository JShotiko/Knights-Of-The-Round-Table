from __future__ import annotations
import logging
from typing import Callable
from knights.providers.base import Provider
from knights.storage.pricing import ModelPrice

_log = logging.getLogger(__name__)


class FactoryNotRegistered(KeyError):
    pass


ProviderFactory = Callable[[str, dict[str, str], dict[str, ModelPrice]], Provider]


_FACTORIES: dict[str, ProviderFactory] = {}


def register_provider_factory(family: str, factory: ProviderFactory) -> None:
    _FACTORIES[family] = factory


def build_provider(
    family: str,
    model: str,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
) -> Provider:
    factory = _FACTORIES.get(family)
    if factory is None:
        raise FactoryNotRegistered(f"No factory registered for family {family!r}")
    return factory(model, secrets, pricing)


def _register_claude() -> None:
    """Register the Claude provider. Imports inside the function to avoid
    circular imports during testing of base/protocol modules."""
    from anthropic import AsyncAnthropic
    from knights.providers.claude import ClaudeProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return ClaudeProvider(
            client=AsyncAnthropic(api_key=secrets.get("ANTHROPIC_API_KEY", "")),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("anthropic", factory)


def _register_openai() -> None:
    from openai import AsyncOpenAI
    from knights.providers.openai import OpenAIProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return OpenAIProvider(
            client=AsyncOpenAI(api_key=secrets.get("OPENAI_API_KEY", "")),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("openai", factory)


def _register_gemini() -> None:
    from google import genai
    from google.genai import types as gtypes
    from knights.providers.gemini import GeminiProvider

    # Match the Anthropic/OpenAI SDK defaults (10 min, 2 retries); genai has
    # no retries by default, so one stalled stream would hang a round.
    http_options = gtypes.HttpOptions(
        timeout=600_000,  # milliseconds
        retry_options=gtypes.HttpRetryOptions(attempts=3),
    )

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return GeminiProvider(
            client=genai.Client(api_key=secrets.get("GEMINI_API_KEY", ""), http_options=http_options),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("google", factory)


def _register_grok() -> None:
    from openai import AsyncOpenAI
    from knights.providers.grok import GrokProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return GrokProvider(
            client=AsyncOpenAI(
                api_key=secrets.get("XAI_API_KEY", ""),
                base_url="https://api.x.ai/v1",
            ),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("xai", factory)


def _register_groq() -> None:
    from openai import AsyncOpenAI
    from knights.providers.groq import GroqProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return GroqProvider(
            client=AsyncOpenAI(
                api_key=secrets.get("GROQ_API_KEY", ""),
                base_url="https://api.groq.com/openai/v1",
            ),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("groq", factory)


def _register_openrouter() -> None:
    from openai import AsyncOpenAI
    from knights.providers.openrouter import OpenRouterProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return OpenRouterProvider(
            client=AsyncOpenAI(
                api_key=secrets.get("OPENROUTER_API_KEY", ""),
                base_url="https://openrouter.ai/api/v1",
            ),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("openrouter", factory)


def _register_ollama() -> None:
    from openai import AsyncOpenAI
    from knights.providers.ollama import OllamaProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        # OLLAMA_BASE_URL lets users override for a non-default daemon (e.g.
        # running on a different port or a remote box on their LAN). Default
        # is the standard local socket.
        base = secrets.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
        return OllamaProvider(
            client=AsyncOpenAI(
                # Ollama ignores the key, but the OpenAI SDK rejects empty.
                api_key="ollama",
                base_url=base,
            ),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("ollama", factory)


for _registrar in (
    _register_claude, _register_openai, _register_gemini, _register_grok,
    _register_groq, _register_openrouter, _register_ollama,
):
    try:
        _registrar()
    except Exception as _e:
        _log.warning("Failed to register provider via %s: %s", _registrar.__name__, _e)

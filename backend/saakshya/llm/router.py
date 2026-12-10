from saakshya.llm.base import LLMProvider
from saakshya.llm.fake import FakeProvider
from saakshya.llm.gemini_provider import GeminiProvider
from saakshya.llm.ollama_provider import OllamaProvider
from saakshya.llm.replay import ReplayProvider


def make_provider(settings, name: str | None = None) -> LLMProvider:
    chosen = name or settings.llm_provider
    replay_only = chosen == "replay"
    if replay_only:
        chosen = settings.replay_source
    if chosen == "ollama":
        inner: LLMProvider = OllamaProvider(settings)
    elif chosen == "gemini":
        inner = GeminiProvider(settings)
    elif chosen == "fake":
        inner = FakeProvider([])
    else:
        raise ValueError(f"unknown LLM provider {chosen!r}")
    if replay_only:
        return ReplayProvider(
            inner, settings.replay_dir, "replay", private_dir=settings.replay_private_dir
        )
    if settings.replay_mode != "off":
        return ReplayProvider(
            inner, settings.replay_dir, settings.replay_mode, private_dir=settings.replay_private_dir
        )
    return inner

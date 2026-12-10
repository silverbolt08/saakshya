import json
from types import SimpleNamespace

import pytest

from saakshya.domain import Confidentiality
from saakshya.llm import (
    FakeProvider,
    GeminiProvider,
    LLMError,
    OllamaProvider,
    ReplayMiss,
    ReplayProvider,
    ResidencyError,
    guard,
    make_provider,
)
from saakshya.llm import gemini_provider as gem_mod
from saakshya.llm import ollama_provider as oll_mod

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}}


def test_fake_round_trip_list_and_callable():
    f = FakeProvider([{"x": 1}, {"x": 2}])
    assert f.generate_json("s", "p", SCHEMA) == {"x": 1}
    assert f.generate_json("s", "p", SCHEMA) == {"x": 2}
    with pytest.raises(LLMError):
        f.generate_json("s", "p", SCHEMA)
    g = FakeProvider(lambda s, p, sc: {"echo": p})
    assert g.generate_json("s", "hi", SCHEMA) == {"echo": "hi"}
    assert g.capabilities.local is True


def test_replay_record_then_replay(tmp_path):
    inner = FakeProvider([{"x": 7}])
    rec = ReplayProvider(inner, tmp_path, "record")
    assert rec.generate_json("s", "p", SCHEMA) == {"x": 7}
    files = list((tmp_path / "fake").glob("*.json"))
    assert len(files) == 1
    stored = json.loads(files[0].read_text(encoding="utf-8"))
    assert stored["provider"] == "fake" and stored["local"] is True
    assert "key" not in json.dumps(stored).lower().replace("provider", "")

    rep = ReplayProvider(None, tmp_path, "replay")
    assert rep.generate_json("s", "p", SCHEMA) == {"x": 7}
    with pytest.raises(ReplayMiss):
        rep.generate_json("s", "other prompt", SCHEMA)


def test_replay_mode_replay_never_calls_inner(tmp_path):
    ReplayProvider(FakeProvider([{"x": 1}]), tmp_path, "record").generate_json("s", "p", SCHEMA)
    boom = FakeProvider(lambda s, p, sc: pytest.fail("inner called"))
    assert ReplayProvider(boom, tmp_path, "replay").generate_json("s", "p", SCHEMA) == {"x": 1}


def test_replay_reads_name_and_local_from_file(tmp_path):
    from saakshya.llm.base import Capabilities

    caps = Capabilities(local=False, max_input_tokens=1000, json_schema=True)
    inner = SimpleNamespace(name="gemini", model="m", capabilities=caps)
    inner.generate_json = lambda s, p, sc: {"x": 3}
    ReplayProvider(inner, tmp_path, "record").generate_json("s", "p", SCHEMA)
    rep = ReplayProvider(None, tmp_path, "replay")
    rep.generate_json("s", "p", SCHEMA)
    assert rep.name == "gemini" and rep.capabilities.local is False


def test_replay_miss_in_record_mode_without_inner():
    with pytest.raises(ValueError):
        ReplayProvider(None, "x", "record")


def _confidential_doc(level):
    return SimpleNamespace(confidentiality=level)


def test_residency_blocks_cloud_for_confidential_without_building_client(monkeypatch, settings):
    def fail(*a, **k):
        pytest.fail("client constructed")

    monkeypatch.setattr(gem_mod.genai, "Client", fail)
    s = settings.model_copy(update={"gemini_api_key": "x"})
    p = GeminiProvider(s)
    for level in (Confidentiality.internal, Confidentiality.confidential):
        with pytest.raises(ResidencyError):
            guard(p, _confidential_doc(level))
    guard(p, _confidential_doc(Confidentiality.public))  # public docs may go to cloud
    guard(FakeProvider([], local=True), _confidential_doc(Confidentiality.confidential))


def test_gemini_without_key_raises(settings, monkeypatch):
    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: pytest.fail("constructed"))
    with pytest.raises(LLMError, match="GEMINI_API_KEY not set"):
        GeminiProvider(settings).generate_json("s", "p", SCHEMA)


def test_gemini_call_shape(settings, monkeypatch):
    seen = {}

    class Models:
        def generate_content(self, **kw):
            seen.update(kw)
            return SimpleNamespace(text='{"x": 5}')

    def client(**kw):
        seen["client"] = kw
        return SimpleNamespace(models=Models())

    monkeypatch.setattr(gem_mod.genai, "Client", client)
    from pydantic import SecretStr

    s = settings.model_copy(update={"gemini_api_key": SecretStr("sekret")})
    p = GeminiProvider(s)
    assert p.generate_json("sys", "prompt", SCHEMA) == {"x": 5}
    assert seen["client"] == {"api_key": "sekret"}
    assert seen["model"] == s.gemini_model and seen["contents"] == "prompt"
    cfg = seen["config"]
    assert cfg["response_mime_type"] == "application/json"
    assert cfg["response_json_schema"] == SCHEMA and cfg["temperature"] == 0
    assert cfg["system_instruction"] == "sys"
    assert p.capabilities.local is False
    assert "sekret" not in repr(p) and "sekret" not in repr(s)


def test_gemini_errors_wrapped_and_key_not_leaked(settings, monkeypatch):
    class Models:
        def generate_content(self, **kw):
            raise RuntimeError("boom key=sekret")

    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: SimpleNamespace(models=Models()))
    s = settings.model_copy(update={"gemini_api_key": "sekret"})
    with pytest.raises(LLMError) as ei:
        GeminiProvider(s).generate_json("s", "p", SCHEMA)
    assert "sekret" not in str(ei.value)


def test_gemini_non_json_raises(settings, monkeypatch):
    class Models:
        def generate_content(self, **kw):
            return SimpleNamespace(text="not json")

    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: SimpleNamespace(models=Models()))
    s = settings.model_copy(update={"gemini_api_key": "k"})
    with pytest.raises(LLMError):
        GeminiProvider(s).generate_json("s", "p", SCHEMA)


def test_ollama_call_shape(settings, monkeypatch):
    seen = {}

    class Client:
        def __init__(self, host=None, **kw):
            seen["host"] = host

        def chat(self, **kw):
            seen.update(kw)
            return SimpleNamespace(message=SimpleNamespace(content='{"x": 9}'))

    monkeypatch.setattr(oll_mod.ollama, "Client", Client)
    p = OllamaProvider(settings)
    assert p.generate_json("sys", "prompt", SCHEMA) == {"x": 9}
    assert seen["host"] == settings.ollama_host
    assert seen["model"] == settings.ollama_model
    assert seen["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "prompt"},
    ]
    assert seen["format"] == SCHEMA
    assert seen["options"] == {"temperature": 0, "seed": 0}
    assert p.capabilities.local is True


def test_ollama_transport_and_json_errors(settings, monkeypatch):
    class Bad:
        def __init__(self, **kw):
            pass

        def chat(self, **kw):
            raise ConnectionError("down")

    monkeypatch.setattr(oll_mod.ollama, "Client", Bad)
    with pytest.raises(LLMError):
        OllamaProvider(settings).generate_json("s", "p", SCHEMA)

    class Junk(Bad):
        def chat(self, **kw):
            return SimpleNamespace(message=SimpleNamespace(content="nope"))

    monkeypatch.setattr(oll_mod.ollama, "Client", Junk)
    with pytest.raises(LLMError):
        OllamaProvider(settings).generate_json("s", "p", SCHEMA)


def test_make_provider(settings, tmp_path):
    assert isinstance(make_provider(settings), OllamaProvider)  # default
    assert isinstance(make_provider(settings, "gemini"), GeminiProvider)
    assert isinstance(make_provider(settings, "fake"), FakeProvider)
    with pytest.raises(ValueError):
        make_provider(settings, "nope")
    s = settings.model_copy(update={"replay_mode": "record", "replay_dir": tmp_path})
    p = make_provider(s, "fake")
    assert isinstance(p, ReplayProvider) and p.name == "fake"

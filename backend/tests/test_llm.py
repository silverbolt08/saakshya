import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from saakshya.domain import Confidentiality
from saakshya.llm import (
    FakeProvider,
    GeminiProvider,
    LLMError,
    OllamaProvider,
    ReplayMiss,
    ReplayProvider,
    ResidencyError,
    generate_for,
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

    rep = ReplayProvider(FakeProvider([]), tmp_path, "replay")
    assert rep.generate_json("s", "p", SCHEMA) == {"x": 7}
    with pytest.raises(ReplayMiss):
        rep.generate_json("s", "other prompt", SCHEMA)


def test_replay_mode_replay_never_calls_inner(tmp_path):
    ReplayProvider(FakeProvider([{"x": 1}]), tmp_path, "record").generate_json("s", "p", SCHEMA)
    boom = FakeProvider(lambda s, p, sc: pytest.fail("inner called"))
    assert ReplayProvider(boom, tmp_path, "replay").generate_json("s", "p", SCHEMA) == {"x": 1}








def _confidential_doc(level):
    return SimpleNamespace(confidentiality=level)


def test_residency_blocks_cloud_for_confidential_without_building_client(monkeypatch, settings):
    def fail(*a, **k):
        pytest.fail("client constructed")

    monkeypatch.setattr(gem_mod.genai, "Client", fail)
    s = settings.model_copy(update={"gemini_api_key": SecretStr("x")})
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
    s = settings.model_copy(update={"gemini_api_key": SecretStr("sekret")})
    p = GeminiProvider(s)
    assert p.generate_json("sys", "prompt", SCHEMA) == {"x": 5}
    assert seen["client"] == {"api_key": "sekret"}
    assert seen["model"] == s.gemini_model and seen["contents"] == "prompt"
    cfg = seen["config"]
    assert cfg["response_mime_type"] == "application/json"
    assert cfg["response_json_schema"] == SCHEMA and cfg["temperature"] == 0
    assert cfg["seed"] == 0
    assert cfg["system_instruction"] == "sys"
    assert p.capabilities.local is False
    assert "sekret" not in repr(p) and "sekret" not in repr(s)


def test_gemini_errors_wrapped_and_key_not_leaked(settings, monkeypatch):
    class Models:
        def generate_content(self, **kw):
            raise RuntimeError("boom key=sekret")

    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: SimpleNamespace(models=Models()))
    s = settings.model_copy(update={"gemini_api_key": SecretStr("sk-test-SECRET")})
    with pytest.raises(LLMError) as ei:
        GeminiProvider(s).generate_json("s", "p", SCHEMA)
    assert "sk-test-SECRET" not in str(ei.value) and "sk-test-SECRET" not in repr(ei.value)


def test_gemini_non_json_raises(settings, monkeypatch):
    class Models:
        def generate_content(self, **kw):
            return SimpleNamespace(text="not json")

    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: SimpleNamespace(models=Models()))
    s = settings.model_copy(update={"gemini_api_key": SecretStr("sk-test-SECRET")})
    with pytest.raises(LLMError) as ei:
        GeminiProvider(s).generate_json("s", "p", SCHEMA)
    assert "sk-test-SECRET" not in str(ei.value) and "sk-test-SECRET" not in repr(ei.value)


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
    assert seen["options"] == {"temperature": 0, "seed": 0, "num_ctx": oll_mod.NUM_CTX,
                              "num_predict": oll_mod.NUM_PREDICT}
    assert p.capabilities.max_input_tokens < oll_mod.NUM_CTX
    assert p.capabilities.local is True


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("http://127.0.0.1:11434", True),
        ("http://127.5.5.5:11434", True),
        ("http://localhost:11434", True),
        ("http://[::1]:11434", True),
        ("http://gpu-box.example.com:11434", False),
        ("http://10.0.0.5:11434", False),
        ("http://127.0.0.1.evil.com:11434", False),
    ],
)
def test_ollama_is_local_only_for_loopback_hosts(settings, host, local):
    settings.ollama_host = host
    assert OllamaProvider(settings).capabilities.local is local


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


def _docs(level):
    return [SimpleNamespace(confidentiality=level)]


@pytest.mark.parametrize("level", [Confidentiality.internal, Confidentiality.confidential, None, "weird"])
def test_generate_for_blocks_cloud_for_anything_not_public(settings, monkeypatch, level):
    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: pytest.fail("constructed"))
    p = GeminiProvider(settings.model_copy(update={"gemini_api_key": SecretStr("k")}))
    with pytest.raises(ResidencyError):
        generate_for(p, _docs(level), "s", "p", SCHEMA)
    with pytest.raises(ResidencyError):
        guard(p, _docs(level)[0])


def test_generate_for_allows_local_and_public(settings, monkeypatch):
    class Client:
        def __init__(self, **kw):
            pass

        def chat(self, **kw):
            return SimpleNamespace(message=SimpleNamespace(content='{"x": 1}'))

    monkeypatch.setattr(oll_mod.ollama, "Client", Client)
    d = _docs(Confidentiality.confidential)
    assert generate_for(OllamaProvider(settings), d, "s", "p", SCHEMA) == {"x": 1}
    assert generate_for(FakeProvider([{"x": 2}]), d, "s", "p", SCHEMA) == {"x": 2}

    class Models:
        def generate_content(self, **kw):
            return SimpleNamespace(text='{"x": 3}')

    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: SimpleNamespace(models=Models()))
    g = GeminiProvider(settings.model_copy(update={"gemini_api_key": SecretStr("k")}))
    assert generate_for(g, _docs(Confidentiality.public), "s", "p", SCHEMA) == {"x": 3}


def test_generate_for_passes_sensitive_flag():
    seen = []

    class P:
        name, model = "p", "m"
        capabilities = FakeProvider([]).capabilities

        def generate_json(self, system, prompt, schema, *, sensitive=False):
            seen.append(sensitive)
            return {}

    generate_for(P(), _docs(Confidentiality.public), "s", "p", SCHEMA)
    generate_for(P(), _docs(Confidentiality.internal), "s", "p", SCHEMA)
    generate_for(P(), [], "s", "p", SCHEMA)
    assert seen == [False, True, False]


def test_replay_atomic_write_leaves_no_temp(tmp_path):
    ReplayProvider(FakeProvider([{"x": 1}]), tmp_path, "record").generate_json("s", "p", SCHEMA)
    names = [f.name for f in (tmp_path / "fake").iterdir()]
    assert len(names) == 1 and names[0].endswith(".json") and ".tmp" not in names[0]


def test_replay_corrupt_file_is_a_miss(tmp_path):
    ReplayProvider(FakeProvider([{"x": 1}]), tmp_path, "record").generate_json("s", "p", SCHEMA)
    f = next((tmp_path / "fake").glob("*.json"))
    f.write_text("{trunc", encoding="utf-8")
    with pytest.raises(ReplayMiss, match=f.name):
        ReplayProvider(FakeProvider([]), tmp_path, "replay").generate_json("s", "p", SCHEMA)
    out = ReplayProvider(FakeProvider([{"x": 5}]), tmp_path, "record").generate_json(
        "s", "p", SCHEMA
    )
    assert out == {"x": 5}
    assert json.loads(f.read_text(encoding="utf-8"))["response"] == {"x": 5}


def test_replay_sensitive_goes_to_private_dir(tmp_path):
    pub = tmp_path / "data" / "replay"
    rec = ReplayProvider(FakeProvider([{"x": 1}]), pub, "record")
    rec.generate_json("s", "p", SCHEMA, sensitive=True)
    assert not pub.exists() or not list(pub.rglob("*.json"))
    assert len(list((tmp_path / "data" / "replay_private" / "fake").glob("*.json"))) == 1
    rep = ReplayProvider(FakeProvider([]), pub, "replay")
    assert rep.generate_json("s", "p", SCHEMA, sensitive=True) == {"x": 1}
    with pytest.raises(ReplayMiss):
        rep.generate_json("s", "p", SCHEMA)  # not in the public dir


def test_replay_private_dir_is_a_setting_not_derived_from_replay_dir(settings, tmp_path):
    assert settings.replay_private_dir == settings.repo_root / "data" / "replay_private"
    s = settings.model_copy(
        update={"replay_dir": tmp_path / "elsewhere" / "replay", "replay_mode": "record",
                "llm_provider": "fake"}
    )
    r = make_provider(s)
    assert r.private_dir == s.replay_private_dir
    assert r.private_dir != r.replay_dir.parent / "replay_private"
    direct = ReplayProvider(FakeProvider([{"x": 1}]), tmp_path / "a" / "replay", "record",
                            private_dir=tmp_path / "priv")
    direct.generate_json("s", "p", SCHEMA, sensitive=True)
    assert len(list((tmp_path / "priv" / "fake").glob("*.json"))) == 1
    assert not (tmp_path / "a" / "replay_private").exists()


def test_gitignore_has_replay_private():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert "data/replay_private/" in (root / ".gitignore").read_text(encoding="utf-8")


def test_make_provider_replay_uses_replay_source_without_network(settings, tmp_path, monkeypatch):
    s = settings.model_copy(update={"replay_dir": tmp_path, "replay_mode": "record"})

    class Client:
        def __init__(self, **kw):
            pass

        def chat(self, **kw):
            return SimpleNamespace(message=SimpleNamespace(content='{"x": 4}'))

    monkeypatch.setattr(oll_mod.ollama, "Client", Client)
    make_provider(s, "ollama").generate_json("s", "p", SCHEMA)

    def boom(**kw):
        pytest.fail("network client built")

    monkeypatch.setattr(oll_mod.ollama, "Client", boom)
    r = make_provider(s.model_copy(update={"replay_mode": "off"}), "replay")
    assert isinstance(r, ReplayProvider) and r.name == "ollama"
    assert r.generate_json("s", "p", SCHEMA) == {"x": 4}


def test_replay_capabilities_fixed_gemini_still_blocks(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(gem_mod.genai, "Client", lambda **k: pytest.fail("constructed"))
    s = settings.model_copy(update={"replay_dir": tmp_path, "replay_source": "gemini"})
    assert s.gemini_api_key is None  # replay needs no key
    r = make_provider(s, "replay")
    assert r.name == "gemini" and r.capabilities.local is False
    with pytest.raises(ResidencyError):
        generate_for(r, _docs(Confidentiality.confidential), "s", "p", SCHEMA)


def test_replay_other_model_is_a_miss(settings, tmp_path, monkeypatch):
    class Client:
        def __init__(self, **kw):
            pass

        def chat(self, **kw):
            return SimpleNamespace(message=SimpleNamespace(content='{"x": 4}'))

    monkeypatch.setattr(oll_mod.ollama, "Client", Client)
    s = settings.model_copy(update={"replay_dir": tmp_path, "replay_mode": "record"})
    make_provider(s, "ollama").generate_json("s", "p", SCHEMA)
    other = s.model_copy(update={"replay_mode": "off", "ollama_model": "other:1b"})
    with pytest.raises(ReplayMiss):
        make_provider(other, "replay").generate_json("s", "p", SCHEMA)


def test_ollama_error_message_only_type_name(settings, monkeypatch):
    class Bad:
        def __init__(self, **kw):
            pass

        def chat(self, **kw):
            raise ConnectionError("http://secret-host:1234 refused")

    monkeypatch.setattr(oll_mod.ollama, "Client", Bad)
    with pytest.raises(LLMError) as ei:
        OllamaProvider(settings).generate_json("s", "p", SCHEMA)
    assert "secret-host" not in str(ei.value) and "ConnectionError" in str(ei.value)


def test_ollama_input_plus_output_fits_the_context_window():
    # the extractor budgets 2.5 chars per token, so declared input + answer cap must fit num_ctx
    assert oll_mod.MAX_INPUT_TOKENS + oll_mod.NUM_PREDICT <= oll_mod.NUM_CTX

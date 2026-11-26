"""Tests for the deepseek-native plugin.

Covers: tool registration (names/toolset/schemas/check_fn), the
_DEFAULT_OFF_TOOLSETS pool-only guarantee, handler payload assembly and
error envelopes (requests mocked — no network), and the DeepSeek TTS
provider contract (voice validation, WAV write, key gating).
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

_PLUGIN_DIR = Path(__file__).resolve().parents[2] / "plugins" / "deepseek-native"


def _load(name: str, filename: str):
    module_name = f"hermes_plugin_tests_deepseek_native_{name}"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, _PLUGIN_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def tools_mod():
    return _load("tools", "tools.py")


@pytest.fixture()
def tts_mod():
    return _load("tts", "tts.py")


def _register_plugin():
    """Run register() with a recording ctx and return the captured calls."""
    init_path = _PLUGIN_DIR / "__init__.py"
    module_name = "hermes_plugin_tests_deepseek_native_init"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, init_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    # Package-style relative imports ("from .tools import ...") need the
    # parent package context — emulate it by preloading siblings.
    mod.__package__ = module_name
    tools_spec = importlib.util.spec_from_file_location(
        f"{module_name}.tools", _PLUGIN_DIR / "tools.py"
    )
    tools_mod = importlib.util.module_from_spec(tools_spec)
    sys.modules[f"{module_name}.tools"] = tools_mod
    tools_spec.loader.exec_module(tools_mod)
    tts_spec = importlib.util.spec_from_file_location(
        f"{module_name}.tts", _PLUGIN_DIR / "tts.py"
    )
    tts_mod = importlib.util.module_from_spec(tts_spec)
    sys.modules[f"{module_name}.tts"] = tts_mod
    tts_spec.loader.exec_module(tts_mod)
    spec.loader.exec_module(mod)

    calls = {"tools": [], "tts_providers": []}

    class _Ctx:
        def register_tool(self, **kw):
            calls["tools"].append(kw)

        def register_tts_provider(self, provider):
            calls["tts_providers"].append(provider)

    mod.register(_Ctx())
    return calls


def test_register_registers_three_tools_and_tts_provider():
    calls = _register_plugin()
    names = {t["name"] for t in calls["tools"]}
    assert names == {"deepseek_web_search", "deepseek_web_fetch", "deepseek_asr"}
    for t in calls["tools"]:
        assert t["toolset"] == "deepseek_native"
        assert callable(t["check_fn"])
        assert t["schema"]["name"] == t["name"]
    assert len(calls["tts_providers"]) == 1
    assert calls["tts_providers"][0].name == "deepseek"


def test_toolset_is_default_off_pool_only():
    """deepseek_native must live in _DEFAULT_OFF_TOOLSETS — visible in
    `hermes tools` but never injected into an agent schema by default."""
    from hermes_cli.tools_config import _DEFAULT_OFF_TOOLSETS

    assert "deepseek_native" in _DEFAULT_OFF_TOOLSETS


def test_check_fn_gates_on_api_key(tools_mod, monkeypatch):
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "")
    assert tools_mod._check_deepseek_available() is False
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "sk-test")
    assert tools_mod._check_deepseek_available() is True


class _Resp:
    def __init__(self, status_code=200, json_data=None, content=b""):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.text = json.dumps(json_data or {})

    def json(self):
        return self._json


def test_web_search_payload_and_slim_results(tools_mod, monkeypatch):
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "sk-test")
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["payload"] = json
        return _Resp(
            200,
            {
                "results": [
                    {
                        "title": "t",
                        "url": "u",
                        "summary": "s",
                        "date": "d",
                        "site_name": "n",
                        "content": "",
                        "rerank_score": 2.0,
                        "authority": 3,
                    }
                ]
            },
        )

    monkeypatch.setattr("requests.post", fake_post)
    out = json.loads(tools_mod._handle_web_search({"query": "q", "count": 999}))
    assert captured["url"] == tools_mod.SEARCH_URL
    # count is clamped to the server-side 1..50 band
    assert captured["payload"]["count"] == 50
    assert "need_content" not in captured["payload"]
    assert out["count"] == 1
    assert out["results"][0]["url"] == "u"
    assert "rerank_score" not in out["results"][0]


def test_web_search_requires_query(tools_mod):
    out = json.loads(tools_mod._handle_web_search({"query": "  "}))
    assert "error" in out


def test_web_search_http_error_envelope(tools_mod, monkeypatch):
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "sk-test")
    monkeypatch.setattr("requests.post", lambda *a, **k: _Resp(429, {"error": "rate"}))
    out = json.loads(tools_mod._handle_web_search({"query": "q"}))
    assert "429" in out["error"]


def test_web_fetch(tools_mod, monkeypatch):
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "sk-test")
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["payload"] = json
        return _Resp(200, {"title": "T", "content": "# md"})

    monkeypatch.setattr("requests.post", fake_post)
    out = json.loads(tools_mod._handle_web_fetch({"url": "https://example.com"}))
    assert captured["payload"] == {"url": "https://example.com"}
    assert out["content"] == "# md"


def test_asr_missing_file(tools_mod, tmp_path):
    out = json.loads(tools_mod._handle_asr({"audio_path": str(tmp_path / "nope.wav")}))
    assert "不存在" in out["error"]


def test_asr_size_limit(tools_mod, tmp_path):
    big = tmp_path / "big.wav"
    big.write_bytes(b"0" * (tools_mod._ASR_MAX_BYTES + 1))
    out = json.loads(tools_mod._handle_asr({"audio_path": str(big)}))
    assert "8 MiB" in out["error"]


def test_asr_upload(tools_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(tools_mod, "_load_api_key", lambda: "sk-test")
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFFfake")
    captured = {}

    def fake_post(url, headers=None, files=None, timeout=None):
        captured["headers"] = headers
        captured["filename"] = files["file"][0]
        return _Resp(200, {"text": "你好", "duration_ms": 1000, "request_id": "r1"})

    monkeypatch.setattr("requests.post", fake_post)
    out = json.loads(tools_mod._handle_asr({"audio_path": str(audio)}))
    assert out["text"] == "你好"
    assert captured["filename"] == "a.wav"
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
    # multipart upload must NOT carry a JSON content-type header
    assert "Content-Type" not in captured["headers"]


def test_tts_provider_availability(tts_mod, monkeypatch):
    monkeypatch.setattr(tts_mod, "_load_api_key", lambda: "")
    assert tts_mod.DeepseekTTSProvider().is_available() is False
    monkeypatch.setattr(tts_mod, "_load_api_key", lambda: "sk-test")
    assert tts_mod.DeepseekTTSProvider().is_available() is True


def test_tts_provider_voices(tts_mod):
    provider = tts_mod.DeepseekTTSProvider()
    ids = {v["id"] for v in provider.list_voices()}
    assert ids == {"stella", "tide"}
    assert provider.default_voice() == "stella"
    assert provider.voice_compatible is True


def test_tts_synthesize_writes_wav(tts_mod, tmp_path, monkeypatch):
    monkeypatch.setattr(tts_mod, "_load_api_key", lambda: "sk-test")
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["payload"] = json
        return _Resp(200, content=b"RIFFwav-bytes")

    monkeypatch.setattr("requests.post", fake_post)
    out = tts_mod.DeepseekTTSProvider().synthesize("你好", str(tmp_path / "o.wav"))
    assert Path(out).read_bytes() == b"RIFFwav-bytes"
    assert captured["payload"] == {"text": "你好", "voice_id": "stella", "format": "wav"}


def test_tts_synthesize_rejects_unknown_voice(tts_mod, monkeypatch):
    monkeypatch.setattr(tts_mod, "_load_api_key", lambda: "sk-test")
    with pytest.raises(ValueError, match="Unknown DeepSeek voice"):
        tts_mod.DeepseekTTSProvider().synthesize("x", "/tmp/o.wav", voice="bob")


def test_tts_synthesize_requires_key(tts_mod, monkeypatch):
    monkeypatch.setattr(tts_mod, "_load_api_key", lambda: "")
    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        tts_mod.DeepseekTTSProvider().synthesize("x", "/tmp/o.wav")


def test_tts_provider_does_not_shadow_builtin_names():
    """The registry must accept 'deepseek' (not a built-in TTS name)."""
    from tools.tts_tool import BUILTIN_TTS_PROVIDERS

    assert "deepseek" not in BUILTIN_TTS_PROVIDERS

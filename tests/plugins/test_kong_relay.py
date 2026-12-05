"""Unit tests for the kong-relay plugin (kong_ask tool)."""

from __future__ import annotations

import json
import subprocess
import sys
from unittest.mock import patch

import pytest


def _load_kong_module():
    """Import the kong-relay plugin module by path (directory name has a hyphen)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "plugins" / "kong-relay" / "__init__.py"
    spec = importlib.util.spec_from_file_location("kong_relay", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def kong():
    return _load_kong_module()


class TestKongSchema:
    def test_schema_shape(self, kong):
        schema = kong.SCHEMA
        assert schema["name"] == "kong_ask"
        props = schema["parameters"]["properties"]
        assert set(props) >= {"prompt", "model", "provider", "timeout"}
        assert schema["parameters"]["required"] == ["prompt"]

    def test_check_fn_requires_script_and_profile(self, kong, monkeypatch, tmp_path):
        monkeypatch.setattr(kong, "CALL_ROLE_SCRIPT", tmp_path / "nope.py")
        monkeypatch.setattr(kong, "KONG_HOME", tmp_path / "nope-dir")
        assert kong._check_kong_available() is False


class TestKongHandler:
    def test_empty_prompt_returns_error(self, kong):
        out = json.loads(kong._handle_kong_ask({"prompt": ""}))
        assert "error" in out

    def test_cmd_construction_with_model_override(self, kong):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return subprocess.CompletedProcess(cmd, 0, stdout="pong", stderr="")

        with patch("subprocess.run", fake_run):
            out = json.loads(
                kong._handle_kong_ask(
                    {"prompt": "hi", "model": "claude-opus-5-5", "provider": "aicentos", "timeout": 120}
                )
            )
        cmd = captured["cmd"]
        assert cmd[0] == sys.executable
        assert cmd[2] == "kong"
        assert "--model" in cmd and "claude-opus-5-5" in cmd
        assert "--provider" in cmd and "aicentos" in cmd
        assert "--timeout" in cmd and "120" in cmd
        assert out["success"] is True
        assert out["output"] == "pong"

    def test_cmd_construction_default_model(self, kong):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        with patch("subprocess.run", fake_run):
            out = json.loads(kong._handle_kong_ask({"prompt": "hi"}))
        assert "--model" not in captured["cmd"]
        assert "--provider" not in captured["cmd"]
        assert out["model"] == "default"

    def test_timeout_returns_error_json(self, kong):
        def fake_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 999)

        with patch("subprocess.run", fake_run):
            out = json.loads(kong._handle_kong_ask({"prompt": "hi", "timeout": 60}))
        assert "error" in out
        assert "超时" in out["error"]

    def test_nonzero_exit_reported(self, kong):
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="boom")

        with patch("subprocess.run", fake_run):
            out = json.loads(kong._handle_kong_ask({"prompt": "hi"}))
        assert out["success"] is False
        assert out["exit_code"] == 2
        assert "stderr" in out

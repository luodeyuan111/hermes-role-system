"""Tests for the per-profile agent.skip_context_files config bridge."""

from __future__ import annotations

import pytest


class TestSkipContextFilesCfg:
    """tui_gateway._skip_context_files_cfg mirrors the profile's config.yaml
    ``agent.skip_context_files`` key into AIAgent session creation."""

    def test_true_when_config_sets_flag(self, monkeypatch):
        import tui_gateway.server as srv

        monkeypatch.setattr(srv, "_load_cfg", lambda: {"agent": {"skip_context_files": True}})
        assert srv._skip_context_files_cfg() is True

    def test_false_when_flag_absent(self, monkeypatch):
        import tui_gateway.server as srv

        monkeypatch.setattr(srv, "_load_cfg", lambda: {"agent": {}})
        assert srv._skip_context_files_cfg() is False

    def test_false_when_config_missing(self, monkeypatch):
        import tui_gateway.server as srv

        monkeypatch.setattr(srv, "_load_cfg", lambda: {})
        assert srv._skip_context_files_cfg() is False

    def test_false_on_loader_error(self, monkeypatch):
        import tui_gateway.server as srv

        def boom():
            raise RuntimeError("config unavailable")

        monkeypatch.setattr(srv, "_load_cfg", boom)
        assert srv._skip_context_files_cfg() is False

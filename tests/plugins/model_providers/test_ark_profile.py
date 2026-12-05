"""Unit tests for the Volcano Engine Ark provider profile.

Ark hosts DeepSeek V-series endpoints (dated IDs like
``deepseek-v4-flash-ga-260731``) that default to thinking-mode ON and enforce
the ``reasoning_content`` echo contract — the same wire trap as the official
DeepSeek API. The profile applies the DeepSeek-style ``extra_body.thinking``
contract keyed on the model prefix, while non-DeepSeek endpoints (GLM, Kimi,
Doubao, Qwen) are left untouched.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def ark_profile():
    """Resolve the registered Ark profile via the real discovery path."""
    import model_tools  # noqa: F401
    import providers

    profile = providers.get_provider_profile("ark")
    assert profile is not None, "ark provider profile must be registered"
    return profile


class TestArkIdentity:
    """Registration metadata the runtime relies on."""

    def test_base_url_and_env(self, ark_profile):
        assert ark_profile.base_url == "https://ark.cn-beijing.volces.com/api/v3"
        assert "ARK_API_KEY" in ark_profile.env_vars

    def test_default_aux_model_non_empty(self, ark_profile):
        assert ark_profile.default_aux_model

    def test_aliases_resolve(self):
        import model_tools  # noqa: F401
        import providers

        assert providers.get_provider_profile("volcengine") is not None
        assert providers.get_provider_profile("volces") is not None


class TestArkThinkingWireShape:
    """``build_api_kwargs_extras`` produces the DeepSeek wire format on Ark."""

    def test_dated_v4_endpoint_default_enables_thinking(self, ark_profile):
        extra_body, top_level = ark_profile.build_api_kwargs_extras(
            reasoning_config=None, model="deepseek-v4-flash-ga-260731"
        )
        assert extra_body == {"thinking": {"type": "enabled"}}
        assert top_level == {}

    def test_dated_v4_endpoint_with_effort(self, ark_profile):
        extra_body, top_level = ark_profile.build_api_kwargs_extras(
            reasoning_config={"enabled": True, "effort": "high"},
            model="deepseek-v4-pro-ga-260813",
        )
        assert extra_body == {"thinking": {"type": "enabled"}}
        assert top_level == {"reasoning_effort": "high"}

    def test_explicitly_disabled_sends_disabled_marker(self, ark_profile):
        extra_body, top_level = ark_profile.build_api_kwargs_extras(
            reasoning_config={"enabled": False}, model="deepseek-v4-flash-ga-260731"
        )
        assert extra_body == {"thinking": {"type": "disabled"}}
        assert top_level == {}


class TestArkModelGating:
    """DeepSeek endpoints get thinking extras; other vendors stay untouched."""

    @pytest.mark.parametrize(
        "model",
        [
            "deepseek-v4-pro-ga-260813",
            "deepseek-v4-flash-ga-260731",
            "deepseek-v4-1-flash-261017",
            "deepseek-reasoner",
        ],
    )
    def test_thinking_capable_models_emit_thinking(self, ark_profile, model):
        extra_body, _ = ark_profile.build_api_kwargs_extras(
            reasoning_config=None, model=model
        )
        assert extra_body == {"thinking": {"type": "enabled"}}

    @pytest.mark.parametrize(
        "model",
        [
            "glm-5-4-261123",
            "kimi-k3-1-pro-261024",
            "doubao-seed-2-1-pro-260915",
            "qwen3-32b-20250429",
            "deepseek-v3-0324",  # explicit V3
            "",
            None,
        ],
    )
    def test_non_thinking_models_emit_nothing(self, ark_profile, model):
        extra_body, top_level = ark_profile.build_api_kwargs_extras(
            reasoning_config={"enabled": True, "effort": "high"}, model=model
        )
        assert extra_body == {}
        assert top_level == {}


class TestArkFullKwargsIntegration:
    """End-to-end through the chat-completions transport."""

    def test_full_kwargs_match_wire_shape(self, ark_profile):
        from agent.transports.chat_completions import ChatCompletionsTransport

        kwargs = ChatCompletionsTransport().build_kwargs(
            model="deepseek-v4-flash-ga-260731",
            messages=[{"role": "user", "content": "ping"}],
            tools=None,
            provider_profile=ark_profile,
            reasoning_config={"enabled": True, "effort": "high"},
            base_url="https://ark.cn-beijing.volces.com/api/v3",
            provider_name="ark",
        )
        assert kwargs["model"] == "deepseek-v4-flash-ga-260731"
        assert kwargs["reasoning_effort"] == "high"
        assert kwargs["extra_body"] == {"thinking": {"type": "enabled"}}

    def test_glm_full_kwargs_omit_thinking(self, ark_profile):
        from agent.transports.chat_completions import ChatCompletionsTransport

        kwargs = ChatCompletionsTransport().build_kwargs(
            model="glm-5-4-261123",
            messages=[{"role": "user", "content": "ping"}],
            tools=None,
            provider_profile=ark_profile,
            reasoning_config={"enabled": True, "effort": "high"},
            base_url="https://ark.cn-beijing.volces.com/api/v3",
            provider_name="ark",
        )
        assert "reasoning_effort" not in kwargs
        assert "extra_body" not in kwargs or "thinking" not in kwargs.get("extra_body", {})


class TestArkCatalog:
    """Ark is selectable in the /model picker with a curated fallback."""

    def test_curated_models_available(self):
        from hermes_cli.models import provider_model_ids

        ids = provider_model_ids("ark")
        assert ids
        assert any(m.startswith("deepseek-v4") for m in ids)

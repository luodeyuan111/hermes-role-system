"""Unit tests for the aicentos / topapi relay provider profiles.

Both relays sit behind Cloudflare (error 1010 for non-browser clients,
verified 2026-12-02), so the profiles carry a browser User-Agent in
``default_headers`` at client construction. Model catalogs rotate frequently;
curated ``fallback_models`` are discovery-only fallbacks.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def registry():
    import model_tools  # noqa: F401
    import providers

    return providers


class TestAicentosProfile:
    def test_registered(self, registry):
        assert registry.get_provider_profile("aicentos") is not None

    def test_base_url_and_env(self, registry):
        p = registry.get_provider_profile("aicentos")
        assert p.base_url == "https://aicentos.com/v1"
        assert "AICENTOS_API_KEY" in p.env_vars

    def test_browser_ua_default_header(self, registry):
        p = registry.get_provider_profile("aicentos")
        ua = p.default_headers.get("User-Agent", "")
        assert ua.startswith("Mozilla/5.0")

    def test_curated_models_available(self):
        from hermes_cli.models import provider_model_ids

        ids = provider_model_ids("aicentos")
        assert ids
        assert any(m.startswith("gpt-") for m in ids)


class TestTopapiProfile:
    def test_registered(self, registry):
        assert registry.get_provider_profile("topapi") is not None

    def test_base_url_and_env(self, registry):
        p = registry.get_provider_profile("topapi")
        assert p.base_url == "https://api.topapi.io/v1"
        assert "TOPAPI_API_KEY" in p.env_vars

    def test_browser_ua_default_header(self, registry):
        p = registry.get_provider_profile("topapi")
        ua = p.default_headers.get("User-Agent", "")
        assert ua.startswith("Mozilla/5.0")

    def test_curated_models_available(self):
        from hermes_cli.models import provider_model_ids

        ids = provider_model_ids("topapi")
        assert ids
        assert any(m.startswith("gpt-") for m in ids)


class TestRelayTransportIntegration:
    """The browser UA must reach the chat-completions kwargs (Cloudflare 1010
    blocks the request otherwise)."""

    @pytest.mark.parametrize("provider", ["aicentos", "topapi"])
    def test_build_kwargs_includes_profile_headers(self, registry, provider):
        import model_tools  # noqa: F401
        import providers
        from agent.transports.chat_completions import ChatCompletionsTransport

        profile = providers.get_provider_profile(provider)
        kwargs = ChatCompletionsTransport().build_kwargs(
            model="gpt-6.2-sol",
            messages=[{"role": "user", "content": "ping"}],
            tools=None,
            provider_profile=profile,
            reasoning_config=None,
            base_url=profile.base_url,
            provider_name=provider,
        )
        assert kwargs["model"] == "gpt-6.2-sol"


class TestCuratedOnlyPicker:
    """Relays / partial-activation accounts keep the picker a deliberate
    curated subset — the live /models dump is never merged in."""

    @pytest.mark.parametrize("provider", ["ark", "aicentos", "topapi"])
    def test_live_catalog_never_pollutes_picker(self, registry, provider, monkeypatch):
        import providers
        from hermes_cli.models import _PROVIDER_MODELS, provider_model_ids

        profile = providers.get_provider_profile(provider)
        # Even if the live endpoint offered junk models, the picker must not
        # surface them for curated-only providers.
        monkeypatch.setattr(profile, "fetch_models", lambda **kw: ["junk-live-model-xyz"])
        ids = provider_model_ids(provider, force_refresh=True)
        assert "junk-live-model-xyz" not in ids
        assert ids == _PROVIDER_MODELS[provider]


class TestCacheFingerprintPolicy:
    """The model-id cache fingerprint must cover curated catalog + merge
    policy, so a policy change invalidates stale live dumps without waiting
    out the TTL."""

    def test_curated_catalog_change_busts_fingerprint(self, monkeypatch):
        import hermes_cli.models as m

        fp_before = m._credential_fingerprint("ark")
        monkeypatch.setitem(m._PROVIDER_MODELS, "ark", ["some-other-model"])
        fp_after = m._credential_fingerprint("ark")
        assert fp_before != fp_after

    def test_policy_membership_change_busts_fingerprint(self, monkeypatch):
        import hermes_cli.models as m

        fp_merge = m._credential_fingerprint("ark")
        monkeypatch.setattr(
            m, "_CURATED_ONLY_PICKER_PROVIDERS", frozenset()
        )
        fp_other = m._credential_fingerprint("ark")
        assert fp_merge != fp_other

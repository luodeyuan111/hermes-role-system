"""TopAPI relay provider profile.

api.topapi.io is a personal-paid OpenAI-compatible relay (GPT / Claude /
Gemini). Two quirks:

- **Cloudflare 1010**: requests without a browser User-Agent were blocked in
  testing (2026-12-02). ``default_headers`` carries a browser UA at client
  construction.
- A separate Claude-native base exists at the root domain (``https://api.topapi.io``,
  no ``/v1``); this profile uses the OpenAI-compatible endpoint only.
- Model IDs are upstream names without provider prefix (``gpt-6.2-astra``,
  ``claude-opus-4-8``); the live ``/v1/models`` catalog is authoritative.
"""

from __future__ import annotations

from providers import register_provider
from providers.base import ProviderProfile

_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

topapi = ProviderProfile(
    name="topapi",
    aliases=("topapi-relay",),
    env_vars=("TOPAPI_API_KEY",),
    display_name="TopAPI Relay",
    description="TopAPI relay (GPT / Claude / Gemini, browser UA required)",
    signup_url="https://topapi.io/",
    base_url="https://api.topapi.io/v1",
    default_headers={"User-Agent": _BROWSER_UA},
    # Verified 2026-12-06: topapi's gemini-* bridge silently DROPS tool
    # schemas on streamed requests — the model answers as if no tools were
    # provided (and no tool_calls chunk ever arrives). Identical payloads
    # with stream=false return tool_calls correctly, so force those models
    # down the non-streaming path.
    non_streaming_model_prefixes=("gemini",),
    fallback_models=(
        # Deliberate curated subset: foreign flagship series only — no
        # Chinese vendors (they have their own direct APIs), no legacy
        # versions, no image-gen models.
        "gpt-6.2-sol",
        "gpt-6.2-astra",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-argon",
    ),
    default_aux_model="",  # empty = main model; aux tasks stay on the curated set
)

register_provider(topapi)

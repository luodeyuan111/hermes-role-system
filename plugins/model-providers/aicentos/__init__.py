"""Aicentos relay provider profile.

aicentos.com is a personal-paid OpenAI-compatible relay (GPT / Claude /
Gemini / DeepSeek / GLM). Two quirks:

- **Cloudflare 1010**: the site sits behind Cloudflare and blocks non-browser
  User-Agents (verified 2026-12-02). Every request must carry a browser UA,
  set here via ``default_headers`` at client construction.
- Model IDs are upstream names without provider prefix (``gpt-6.2-sol``,
  ``claude-opus-5-5``); the live ``/v1/models`` catalog is authoritative and
  rotates frequently.
"""

from __future__ import annotations

from providers import register_provider
from providers.base import ProviderProfile

_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

aicentos = ProviderProfile(
    name="aicentos",
    aliases=("aicentos-relay",),
    env_vars=("AICENTOS_API_KEY",),
    display_name="Aicentos Relay",
    description="Aicentos relay (GPT / Claude / Gemini / DeepSeek, browser UA required)",
    signup_url="https://aicentos.com/",
    base_url="https://aicentos.com/v1",
    default_headers={"User-Agent": _BROWSER_UA},
    fallback_models=(
        # Deliberate curated subset: flagship chat models only — no suffix
        # variants (max/fast = expensive), no Gemini (overpriced on this
        # relay), no image-gen models.
        "gpt-6.2-sol",
        "gpt-6.2-astra",
        "claude-opus-5-5",
        "claude-fable-5-2",
    ),
    default_aux_model="",  # empty = main model; aux tasks stay on the curated set
)

register_provider(aicentos)

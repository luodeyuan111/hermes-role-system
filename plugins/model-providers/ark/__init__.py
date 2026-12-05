"""Volcano Engine Ark provider profile.

Ark (ark.cn-beijing.volces.com) is ByteDance's OpenAI-compatible relay: one
``ARK_API_KEY`` reaches DeepSeek / GLM / Kimi / Doubao / Qwen endpoint IDs.
Model IDs are dated endpoint names (e.g. ``deepseek-v4-1-flash-261017``),
not the upstream vendors' own IDs.

Wire quirks mirror the DeepSeek profile: the DeepSeek V-series endpoints on
Ark default to thinking-mode ON and return ``reasoning_content``, which
subsequent turns must echo back — the same HTTP 400 echo trap as the
official API. So the same ``extra_body.thinking`` contract is applied, keyed
on the model name; non-DeepSeek endpoints (GLM, Kimi, Doubao, Qwen) are left
untouched.
"""

from __future__ import annotations

from typing import Any

from providers import register_provider
from providers.base import ProviderProfile


def _model_supports_thinking(model: str | None) -> bool:
    """DeepSeek thinking-capable endpoint families hosted on Ark.

    Ark endpoint IDs keep the upstream name as prefix
    (``deepseek-v4-1-flash-261017``, ``deepseek-v4-pro-ga-260813``), so the
    same ``deepseek-v<N>*`` shape test as the official DeepSeek profile
    applies. v3 explicitly excluded (no thinking mode).
    """
    m = (model or "").strip().lower()
    if not m:
        return False
    if m.startswith("deepseek-v") and not m.startswith("deepseek-v3"):
        return True
    if m == "deepseek-reasoner":
        return True
    return False


class ArkProfile(ProviderProfile):
    """Volcano Engine Ark — DeepSeek-style thinking extras, keyed on model."""

    def build_api_kwargs_extras(
        self, *, reasoning_config: dict | None = None, model: str | None = None, **context
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        extra_body: dict[str, Any] = {}
        top_level: dict[str, Any] = {}

        if not _model_supports_thinking(model):
            return extra_body, top_level

        enabled = True
        if isinstance(reasoning_config, dict) and reasoning_config.get("enabled") is False:
            enabled = False

        extra_body["thinking"] = {"type": "enabled" if enabled else "disabled"}

        if not enabled:
            return extra_body, top_level

        if isinstance(reasoning_config, dict):
            effort = (reasoning_config.get("effort") or "").strip().lower()
            if effort in {"xhigh", "max", "ultra"}:
                top_level["reasoning_effort"] = "max"
            elif effort in {"low", "medium", "high"}:
                top_level["reasoning_effort"] = effort

        return extra_body, top_level


ark = ArkProfile(
    name="ark",
    aliases=("volcengine", "volces"),
    env_vars=("ARK_API_KEY",),
    display_name="Volcano Engine Ark",
    description="Volcano Engine Ark (DeepSeek / GLM / Kimi / Doubao relay)",
    signup_url="https://www.volcengine.com/product/ark",
    supports_vision=True,
    fallback_models=(
        # Only endpoints actually activated on the club account; Ark 404s
        # (ModelNotOpen) for everything else until activated in the console.
        # The 1017 generation supersedes the older 0731 snapshot.
        "deepseek-v4-1-flash-261017",
    ),
    base_url="https://ark.cn-beijing.volces.com/api/v3",
    default_aux_model="deepseek-v4-1-flash-261017",
)

register_provider(ark)

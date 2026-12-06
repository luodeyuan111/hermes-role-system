"""TopApi image generation backend.

Exposes the TopApi relay (api.topapi.io) image models as an
:class:`ImageGenProvider` implementation. TopApi is an OpenAI-compatible
relay — image generation goes through ``POST /v1/images/generations`` with
the same request shape as OpenAI, but the response varies by upstream
model: the ``gpt-image-2.6-*`` endpoints return ``b64_json`` while the
``nano-banana-*`` endpoints (Gemini image models behind the relay) return
an ephemeral URL. Both shapes are cached to disk locally so the gateway
never re-fetches an expired URL.

The relay sits behind Cloudflare and rejects non-browser user agents
(1010), so every request sends a browser UA — same contract as the
``topapi`` model-provider profile in ``plugins/model-providers/``.

Selection precedence (first hit wins):

1. ``TOPAPI_IMAGE_MODEL`` env var (escape hatch for scripts / tests)
2. ``image_gen.topapi.model`` in ``config.yaml``
3. ``image_gen.model`` in ``config.yaml`` (when it's one of our model IDs)
4. :data:`DEFAULT_MODEL` — ``gpt-image-2.6-flare``
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from agent.image_gen_provider import (
    DEFAULT_ASPECT_RATIO,
    ImageGenProvider,
    error_response,
    resolve_aspect_ratio,
    save_b64_image,
    save_url_image,
    success_response,
)

logger = logging.getLogger(__name__)


BASE_URL = "https://api.topapi.io/v1"

# Cloudflare 1010 guard on the relay — non-browser agents are rejected.
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Model catalog
# ---------------------------------------------------------------------------
#
# Response shape differs by family (verified against the live relay
# 2026-12-06):
#   gpt-image-2.6-*  → data[0].b64_json
#   nano-banana-*    → data[0].url (ephemeral — must be cached locally)

_MODELS: Dict[str, Dict[str, Any]] = {
    "gpt-image-2.6-flare": {
        "display": "GPT Image 2.6 (Flare)",
        "speed": "~30s",
        "strengths": "GPT image flagship, strongest prompt adherence",
    },
    "gpt-image-2.6-sunburst": {
        "display": "GPT Image 2.6 (Sunburst)",
        "speed": "~30s",
        "strengths": "GPT image flagship variant (sunburst flavor)",
    },
    "nano-banana-2.1": {
        "display": "Nano Banana 2.1 (Gemini image)",
        "speed": "~40s",
        "strengths": "Gemini-based image model — different aesthetic family",
    },
}

DEFAULT_MODEL = "gpt-image-2.6-flare"

_SIZES = {
    "landscape": "1536x1024",
    "square": "1024x1024",
    "portrait": "1024x1536",
}


def _load_image_gen_config() -> Dict[str, Any]:
    """Read ``image_gen`` from config.yaml (returns {} on any failure)."""
    try:
        from hermes_cli.config import load_config

        cfg = load_config()
        section = cfg.get("image_gen") if isinstance(cfg, dict) else None
        return section if isinstance(section, dict) else {}
    except Exception as exc:
        logger.debug("Could not load image_gen config: %s", exc)
        return {}


def _resolve_model() -> str:
    """Decide which model to use."""
    env_override = os.environ.get("TOPAPI_IMAGE_MODEL")
    if env_override and env_override in _MODELS:
        return env_override

    cfg = _load_image_gen_config()
    topapi_cfg = cfg.get("topapi") if isinstance(cfg.get("topapi"), dict) else {}
    candidate: Optional[str] = None
    if isinstance(topapi_cfg, dict):
        value = topapi_cfg.get("model")
        if isinstance(value, str) and value in _MODELS:
            candidate = value
    if candidate is None:
        top = cfg.get("model")
        if isinstance(top, str) and top in _MODELS:
            candidate = top
    return candidate or DEFAULT_MODEL


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class TopApiImageGenProvider(ImageGenProvider):
    """TopApi relay ``images.generate`` backend — gpt-image-2.6 & nano-banana."""

    @property
    def name(self) -> str:
        return "topapi"

    @property
    def display_name(self) -> str:
        return "TopApi"

    def is_available(self) -> bool:
        return bool(os.environ.get("TOPAPI_API_KEY"))

    def list_models(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": model_id,
                "display": meta["display"],
                "speed": meta["speed"],
                "strengths": meta["strengths"],
                "price": "varies",
            }
            for model_id, meta in _MODELS.items()
        ]

    def default_model(self) -> Optional[str]:
        return DEFAULT_MODEL

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": "TopApi",
            "badge": "paid",
            "tag": "gpt-image-2.6 & nano-banana via the TopApi relay — text-to-image",
            "env_vars": [
                {
                    "key": "TOPAPI_API_KEY",
                    "prompt": "TopApi relay API key",
                    "url": "https://api.topapi.io",
                },
            ],
        }

    def capabilities(self) -> Dict[str, Any]:
        # Only text-to-image has been verified against the live relay; the
        # edit endpoint has not been exercised, so don't advertise it.
        return {"modalities": ["text"], "max_reference_images": 0}

    def generate(
        self,
        prompt: str,
        aspect_ratio: str = DEFAULT_ASPECT_RATIO,
        *,
        image_url: Optional[str] = None,
        reference_image_urls: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        prompt = (prompt or "").strip()
        aspect = resolve_aspect_ratio(aspect_ratio)

        if not prompt:
            return error_response(
                error="Prompt is required and must be a non-empty string",
                error_type="invalid_argument",
                provider="topapi",
                aspect_ratio=aspect,
            )

        api_key = os.environ.get("TOPAPI_API_KEY")
        if not api_key:
            return error_response(
                error=(
                    "TOPAPI_API_KEY not set. Run `hermes tools` → Image "
                    "Generation → TopApi to configure, or `hermes setup` "
                    "to add the key."
                ),
                error_type="auth_required",
                provider="topapi",
                aspect_ratio=aspect,
            )

        try:
            import requests
        except ImportError:
            return error_response(
                error="requests package not installed",
                error_type="missing_dependency",
                provider="topapi",
                aspect_ratio=aspect,
            )

        model = _resolve_model()
        size = _SIZES.get(aspect, _SIZES["square"])

        payload = {"model": model, "prompt": prompt, "n": 1, "size": size}
        try:
            resp = requests.post(
                f"{BASE_URL}/images/generations",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "User-Agent": _BROWSER_UA,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=180,
            )
            resp.raise_for_status()
            body = resp.json()
        except Exception as exc:
            logger.debug("TopApi image generation failed", exc_info=True)
            return error_response(
                error=f"TopApi image generation failed: {exc}",
                error_type="api_error",
                provider="topapi",
                model=model,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        data = body.get("data") if isinstance(body, dict) else None
        if not data:
            return error_response(
                error="TopApi returned no image data",
                error_type="empty_response",
                provider="topapi",
                model=model,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        first = data[0]
        b64 = first.get("b64_json")
        url = first.get("url")

        if b64:
            try:
                saved_path = save_b64_image(b64, prefix=f"topapi_{model}")
            except Exception as exc:
                return error_response(
                    error=f"Could not save image to cache: {exc}",
                    error_type="io_error",
                    provider="topapi",
                    model=model,
                    prompt=prompt,
                    aspect_ratio=aspect,
                )
            image_ref = str(saved_path)
        elif url:
            # nano-banana returns an ephemeral URL — cache the bytes locally
            # so the gateway never tries to fetch it after expiry (same
            # rationale as the xAI/OpenAI providers). The relay's CDN
            # (flow.wowz.cloud) throttles to ~10KB/s, so give the download
            # a much longer budget than the default 60s.
            try:
                saved_path = save_url_image(url, prefix=f"topapi_{model}", timeout=300.0)
            except Exception as exc:
                logger.warning(
                    "TopApi image URL %s could not be cached (%s); falling back to bare URL.",
                    url,
                    exc,
                )
                image_ref = url
            else:
                image_ref = str(saved_path)
        else:
            return error_response(
                error="TopApi response contained neither b64_json nor URL",
                error_type="empty_response",
                provider="topapi",
                model=model,
                prompt=prompt,
                aspect_ratio=aspect,
            )

        extra: Dict[str, Any] = {"size": size}
        upstream = body.get("model")
        if upstream and upstream != model:
            extra["upstream_model"] = upstream

        return success_response(
            image=image_ref,
            model=model,
            prompt=prompt,
            aspect_ratio=aspect,
            provider="topapi",
            modality="text",
            extra=extra,
        )


# ---------------------------------------------------------------------------
# Plugin entry point
# ---------------------------------------------------------------------------


def register(ctx) -> None:
    """Plugin entry point — wire ``TopApiImageGenProvider`` into the registry."""
    ctx.register_image_gen_provider(TopApiImageGenProvider())

"""deepseek-native plugin — bundled, auto-loaded.

DeepSeek 全家桶原生能力（2026-11 起与对话模型共用 DEEPSEEK_API_KEY）：

- ``deepseek_web_search`` / ``deepseek_web_fetch`` / ``deepseek_asr`` —
  registered into the ``deepseek_native`` toolset, which is listed in
  ``_DEFAULT_OFF_TOOLSETS``: in the pool (`hermes tools` 可见) but NOT
  injected into any agent schema until explicitly enabled per platform.
- ``deepseek`` TTS provider — registered via the TTSProvider ABC; any
  profile can switch with ``tts.provider: deepseek`` in its config.yaml
  (currently enabled for velya-rp). Voices: stella (女声), tide (男声).
"""

from __future__ import annotations

from .tools import (
    DEEPSEEK_ASR_SCHEMA,
    DEEPSEEK_WEB_FETCH_SCHEMA,
    DEEPSEEK_WEB_SEARCH_SCHEMA,
    _check_deepseek_available,
    _handle_asr,
    _handle_web_fetch,
    _handle_web_search,
)
from .tts import DeepseekTTSProvider

_TOOLS = (
    ("deepseek_web_search", DEEPSEEK_WEB_SEARCH_SCHEMA, _handle_web_search, "🔍"),
    ("deepseek_web_fetch", DEEPSEEK_WEB_FETCH_SCHEMA, _handle_web_fetch, "📄"),
    ("deepseek_asr", DEEPSEEK_ASR_SCHEMA, _handle_asr, "🎙"),
)


def register(ctx) -> None:
    """Register DeepSeek native tools + the TTS provider."""
    for name, schema, handler, emoji in _TOOLS:
        ctx.register_tool(
            name=name,
            toolset="deepseek_native",
            schema=schema,
            handler=handler,
            check_fn=_check_deepseek_available,
            emoji=emoji,
        )
    ctx.register_tts_provider(DeepseekTTSProvider())

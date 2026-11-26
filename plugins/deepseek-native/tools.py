"""DeepSeek 全家桶原生能力 tools — web search / web fetch / ASR.

DeepSeek opened its in-app capabilities as standalone JSON APIs (2026-11):
same ``DEEPSEEK_API_KEY`` Bearer auth, base ``https://api.deepseek.com``:

- ``POST /v1/tools/search``  structured web search (自研搜索引擎)
- ``POST /v1/tools/fetch``   single page → Markdown
- ``POST /v1/tools/asr``     audio file → text (16-bit PCM WAV / Ogg Opus,
                             ≤8 MiB, ≤120 s, 21 languages auto-detected)
- ``POST /v1/tools/tts``     text → speech (handled by ``tts.py`` as a
                             TTSProvider, not a model tool)

These are registered into the ``deepseek_native`` toolset, which lives in
``_DEFAULT_OFF_TOOLSETS`` — visible in `hermes tools` (大池子) but never
injected into an agent's schema until explicitly enabled per platform, so
idle profiles pay zero context cost. check_fn gates on the API key: without
``DEEPSEEK_API_KEY`` the tools stay registered but hidden from the model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.registry import tool_error, tool_result

SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
ASR_URL = "https://api.deepseek.com/v1/tools/asr"

_SEARCH_TIMEOUT = 30
_FETCH_TIMEOUT = 60
_ASR_TIMEOUT = 120

# Server-side limits (API docs, 2026-11).
_SEARCH_COUNT_MAX = 50
_ASR_MAX_BYTES = 8 * 1024 * 1024


def _load_api_key() -> str:
    """Resolve the DeepSeek key through the live config (env + .env chain)."""
    try:
        from hermes_cli.config import get_env_value

        return (get_env_value("DEEPSEEK_API_KEY") or "").strip()
    except Exception:
        import os

        return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def _check_deepseek_available() -> bool:
    """check_fn gate: tools stay registered (visible in `hermes tools`) but
    the schema is withheld from the model when no credential is configured."""
    return bool(_load_api_key())


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {_load_api_key()}",
        "Content-Type": "application/json",
    }


DEEPSEEK_WEB_SEARCH_SCHEMA = {
    "name": "deepseek_web_search",
    "description": (
        "Search the web with DeepSeek's native search engine. Returns "
        "structured results (title/url/summary/date/authority). Supports "
        "operators in the query: site:, -site:, lang:, after:, before:, "
        "exact-phrase quotes."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query (1-128 chars; operators like site:/lang:/after: allowed).",
            },
            "count": {
                "type": "integer",
                "description": "Number of results, 1-50 (default 10).",
            },
            "need_content": {
                "type": "boolean",
                "description": "Also return full page text per result (default false — summaries only).",
            },
        },
        "required": ["query"],
    },
}

DEEPSEEK_WEB_FETCH_SCHEMA = {
    "name": "deepseek_web_fetch",
    "description": (
        "Fetch a single web page via DeepSeek's native fetch API and get "
        "its content as Markdown."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "HTTP/HTTPS URL of the page to fetch.",
            },
        },
        "required": ["url"],
    },
}

DEEPSEEK_ASR_SCHEMA = {
    "name": "deepseek_asr",
    "description": (
        "Transcribe a LOCAL audio file with DeepSeek's native ASR. Accepts "
        "16-bit PCM WAV or Ogg Opus, max 8 MiB / 120 seconds; language "
        "(zh/yue/en/ja/...21 total) is auto-detected."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "audio_path": {
                "type": "string",
                "description": "Absolute path to the local audio file (wav or ogg/opus).",
            },
        },
        "required": ["audio_path"],
    },
}


def _handle_web_search(args: dict, **kw: Any) -> str:
    import requests

    query = str(args.get("query") or "").strip()
    if not query:
        return tool_error("query is required")
    try:
        count = int(args.get("count") or 10)
    except (TypeError, ValueError):
        count = 10
    count = max(1, min(_SEARCH_COUNT_MAX, count))
    payload = {"query": query, "count": count}
    if args.get("need_content"):
        payload["need_content"] = True
    try:
        resp = requests.post(
            SEARCH_URL, headers=_headers(), json=payload, timeout=_SEARCH_TIMEOUT
        )
    except requests.RequestException as exc:
        return tool_error(f"DeepSeek search request failed: {exc}")
    if resp.status_code != 200:
        return tool_error(f"DeepSeek search HTTP {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    results = data.get("results") or []
    # Slim each entry to what a model actually reads; keep ordering.
    slim = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "summary": r.get("summary"),
            "date": r.get("date"),
            "site_name": r.get("site_name"),
            **({"content": r.get("content")} if r.get("content") else {}),
        }
        for r in results
    ]
    return tool_result({"count": len(slim), "results": slim})


def _handle_web_fetch(args: dict, **kw: Any) -> str:
    import requests

    url = str(args.get("url") or "").strip()
    if not url:
        return tool_error("url is required")
    try:
        resp = requests.post(
            FETCH_URL, headers=_headers(), json={"url": url}, timeout=_FETCH_TIMEOUT
        )
    except requests.RequestException as exc:
        return tool_error(f"DeepSeek fetch request failed: {exc}")
    if resp.status_code != 200:
        return tool_error(f"DeepSeek fetch HTTP {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    return tool_result({"title": data.get("title", ""), "content": data.get("content", "")})


def _handle_asr(args: dict, **kw: Any) -> str:
    import requests

    audio_path = str(args.get("audio_path") or "").strip()
    if not audio_path:
        return tool_error("audio_path is required")
    path = Path(audio_path).expanduser()
    if not path.is_file():
        return tool_error(f"音频文件不存在：{path}")
    size = path.stat().st_size
    if size > _ASR_MAX_BYTES:
        return tool_error(
            f"音频超过 DeepSeek ASR 的 8 MiB 上限（{size / 1024 / 1024:.1f} MiB）"
        )
    try:
        with open(path, "rb") as f:
            resp = requests.post(
                ASR_URL,
                headers={"Authorization": _headers()["Authorization"]},
                files={"file": (path.name, f)},
                timeout=_ASR_TIMEOUT,
            )
    except requests.RequestException as exc:
        return tool_error(f"DeepSeek ASR request failed: {exc}")
    if resp.status_code != 200:
        return tool_error(f"DeepSeek ASR HTTP {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    return tool_result(
        {
            "text": data.get("text", ""),
            "duration_ms": data.get("duration_ms"),
            "request_id": data.get("request_id"),
        }
    )

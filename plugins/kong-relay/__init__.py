"""kong-relay plugin — bundled, auto-loaded.

裸模型角色「箜」（kong）的集群调用出口：

- ``kong_ask`` — registered into the ``kong`` toolset. As of 2026-12-06 it
  is default-ENABLED for every role and platform (removed from
  ``_DEFAULT_OFF_TOOLSETS`` per user decision: all roles should be able to
  pick model traits for sub-agent tasks, kong included); individual
  profiles can still trim it via their ``tools.disabled`` denylist.
  Wraps ``scripts/call_role.py kong`` with first-class ``model`` /
  ``provider`` parameters so other roles can pick the model whose traits
  fit the sub-agent task (e.g. kimi-k3.1-pro for reasoning,
  claude-opus-5-5 for writing, a small model for churn work).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

CALL_ROLE_SCRIPT = Path(os.path.expanduser("~/.hermes/scripts/call_role.py"))
KONG_HOME = Path(os.path.expanduser("~/.hermes/profiles/kong"))

SCHEMA = {
    "name": "kong_ask",
    "description": (
        "调用裸模型角色「箜」（kong）：无人格、无记忆、无技能池的裸 Hermes 实例，"
        "专门用于发挥指定模型的原生能力。每个模型有各自特点，用 model/provider "
        "按需取用（如 kimi-k3.1-pro 推理、aicentos/claude-opus-5-5 写作、"
        "ark/deepseek-v4-flash-ga-260731 批量粗活）。不给 model 时用箜的默认模型。"
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "交给箜执行的任务文本。",
            },
            "model": {
                "type": "string",
                "description": "模型覆盖（如 kimi-k3.1-pro / claude-opus-5-5 / gpt-6.2-sol）。不给则用箜的默认模型。",
            },
            "provider": {
                "type": "string",
                "description": "provider 覆盖（kimi-coding / ark / aicentos / topapi / deepseek / zai），配合 model 使用。",
            },
            "timeout": {
                "type": "integer",
                "description": "调用超时秒数（默认 240）。",
            },
        },
        "required": ["prompt"],
    },
}


def _check_kong_available() -> bool:
    return CALL_ROLE_SCRIPT.exists() and KONG_HOME.is_dir()


def _handle_kong_ask(args, **kwargs):
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return json.dumps({"error": "prompt 不能为空"}, ensure_ascii=False)

    cmd = [sys.executable, str(CALL_ROLE_SCRIPT), "kong", prompt]
    timeout = args.get("timeout") or 240
    provider = str(args.get("provider") or "").strip()
    model = str(args.get("model") or "").strip()
    if provider:
        cmd += ["--provider", provider]
    if model:
        cmd += ["--model", model]
    cmd += ["--timeout", str(int(timeout))]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=int(timeout) + 30,
        )
    except subprocess.TimeoutExpired:
        return json.dumps(
            {"error": f"kong 调用超时（{timeout}s）", "model": model or "default"},
            ensure_ascii=False,
        )
    except Exception as exc:
        return json.dumps({"error": f"kong 调用失败：{exc}"}, ensure_ascii=False)

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    # hermes CLI 的噪音行（tirith 提示、session_id 行）不进结果。
    noise_prefixes = ("⚠", "session_id:", "[call_role]")
    out = "\n".join(
        line for line in out.splitlines()
        if line.strip() and not line.strip().startswith(noise_prefixes)
    ).strip()
    result = {
        "success": proc.returncode == 0,
        "exit_code": proc.returncode,
        "model": model or "default",
        "provider": provider or "default",
        "output": out,
    }
    if err and proc.returncode != 0:
        result["stderr"] = err[-2000:]
    return json.dumps(result, ensure_ascii=False)


def register(ctx) -> None:
    ctx.register_tool(
        name="kong_ask",
        toolset="kong",
        schema=SCHEMA,
        handler=_handle_kong_ask,
        check_fn=_check_kong_available,
        emoji="🕳",
    )

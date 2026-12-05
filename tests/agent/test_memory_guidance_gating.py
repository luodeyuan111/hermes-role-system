"""Memory-guidance gating: profiles with memory OFF must not see the
"you have persistent memory" promise in their system prompt.

The memory tool name stays registered (core), so the guidance gate must
look at actual memory state (skip_memory / _memory_enabled), not tool
presence. Regression test for kong (bare profile) seeing MEMORY_GUIDANCE
despite memory_enabled=false.
"""

from __future__ import annotations

import pytest


def _build_prompt(skip_memory: bool) -> str:
    import os

    from run_agent import AIAgent
    from agent.system_prompt import build_system_prompt_parts

    agent = AIAgent(
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key="sk-fake",
        model="deepseek-flash",
        max_iterations=1,
        quiet_mode=True,
        skip_context_files=True,
        skip_memory=skip_memory,
    )
    return build_system_prompt_parts(agent)["stable"]


class TestMemoryGuidanceGating:
    def test_guidance_absent_when_skip_memory(self):
        assert "persistent memory" not in _build_prompt(skip_memory=True)

    def test_guidance_present_when_memory_enabled(self):
        # skip_memory=False + default config (memory_enabled=True) → the
        # promise is true, so the guidance must stay.
        assert "persistent memory" in _build_prompt(skip_memory=False)

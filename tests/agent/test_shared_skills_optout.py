"""Tests for the .no-shared-skills bare-profile opt-out marker.

Named profiles normally scan the default home's ``skills/`` pool by
reference. Bare profiles (kong) carry a ``.no-shared-skills`` marker file
that opts them out so no default-home personal skills leak into their
identity.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def profile_env(tmp_path, monkeypatch):
    """Fake profile layout: <root>/profiles/<name> + default home with skills."""
    import agent.file_safety as fs
    import hermes_cli.profiles as prof

    root = tmp_path / ".hermes"
    default_home = root
    shared_skills = default_home / "skills"
    shared_skills.mkdir(parents=True)
    kong_home = root / "profiles" / "kong"
    kong_home.mkdir(parents=True)

    monkeypatch.setattr(fs, "_resolve_active_profile_name", lambda: "kong")
    def _get_profile_dir(name):
        if name == "default":
            return default_home
        return root / "profiles" / name

    monkeypatch.setattr(prof, "get_profile_dir", _get_profile_dir)
    return kong_home


class TestSharedSkillsOptOut:
    def test_marker_file_opts_out(self, profile_env):
        from agent.skill_utils import get_shared_skills_dirs

        (profile_env / ".no-shared-skills").touch()
        assert get_shared_skills_dirs() == []

    def test_no_marker_includes_shared_pool(self, profile_env):
        from agent.skill_utils import get_shared_skills_dirs

        dirs = get_shared_skills_dirs()
        assert len(dirs) == 1
        assert dirs[0].name == "skills"

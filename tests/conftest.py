"""Shared test fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_preset_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the user's real ``~/.meg/presets.toml``."""
    path = tmp_path / "presets.toml"
    monkeypatch.setattr("meg.presets.presets_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def _isolated_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from real skill folders (``~/.agents``, ``~/.claude``, the repo).

    Returns the folder tests use as "home": its ``.agents/skills`` is the user scope.
    Project skills are searched from ``<tmp>/work``.
    """
    home = tmp_path / "skills-home"
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    monkeypatch.setattr(
        "meg.skills.user_skill_dirs",
        lambda: (home / ".agents" / "skills", home / ".claude" / "skills"),
    )
    monkeypatch.setattr("meg.skills.default_start", lambda: work)
    return home


@pytest.fixture(autouse=True)
def _isolated_api_key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the user's real ``~/.meg/.env``."""
    path = tmp_path / "meg-home" / ".env"
    monkeypatch.setattr("meg.config.api_key_file", lambda: path)
    return path


@pytest.fixture(autouse=True)
def _isolated_ffmpeg_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from an FFmpeg the user let Meg download (``~/.meg/tools``)."""
    path = tmp_path / "tools" / "ffmpeg"
    monkeypatch.setattr("meg.tools.managed_dir", lambda: path)
    return path

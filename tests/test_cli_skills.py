"""Skills in the CLI: meg skills, --no-skills, and the generate/fix flow."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from meg import cli
from meg.cli import app
from meg.skills import SkillSession, load_skills

runner = CliRunner()

ANSWER = "\n".join(
    [
        "COMMAND:",
        "ffmpeg -i in.mov -vf drawtext=text=x out.mov",
        "EXPLANATION:",
        "- House (burnins): timecode at bottom center.",
    ]
)


def write_skill(root: Path, name: str, description: str, body: str) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n", encoding="utf-8"
    )
    return folder


class ScriptedProvider:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.systems: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.systems.append(system)
        return self.replies.pop(0)


def use_provider(monkeypatch, provider: ScriptedProvider) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr("meg.cli.create_provider", lambda *args, **kwargs: provider)


def user_skills(home: Path) -> Path:
    return home / ".agents" / "skills"


def test_generate_sends_requested_skill_and_shows_house_bullet(monkeypatch, _isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center, 5% margin.")
    provider = ScriptedProvider("SKILLS: burnins", ANSWER)
    use_provider(monkeypatch, provider)

    result = runner.invoke(app, ["burn in timecode"])

    assert result.exit_code == 0, result.output
    assert "<name>burnins</name>" in provider.systems[0]
    assert "TC bottom center, 5% margin." in provider.systems[1]
    assert "House (burnins)" in result.stdout
    assert "Using skills" not in result.stdout  # default output stays minimal
    assert "SKILLS:" not in result.stdout


def test_verbose_names_available_and_used_skills(monkeypatch, _isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center.")
    use_provider(monkeypatch, ScriptedProvider("SKILLS: burnins", ANSWER))

    result = runner.invoke(app, ["--verbose", "burn in timecode"])

    assert result.exit_code == 0, result.output
    assert "Skills available: burnins" in result.stdout
    assert "Using skills: burnins" in result.stdout


def test_no_skills_flag_leaves_skills_out(monkeypatch, _isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center.")
    provider = ScriptedProvider(ANSWER)
    use_provider(monkeypatch, provider)

    result = runner.invoke(app, ["--no-skills", "burn in timecode"])

    assert result.exit_code == 0, result.output
    assert len(provider.systems) == 1
    assert "House skills" not in provider.systems[0]


def test_without_skill_folders_one_call_and_no_skills_section(monkeypatch) -> None:
    provider = ScriptedProvider(ANSWER)
    use_provider(monkeypatch, provider)
    result = runner.invoke(app, ["burn in timecode"])
    assert result.exit_code == 0, result.output
    assert len(provider.systems) == 1 and "House skills" not in provider.systems[0]


def test_skill_asked_for_during_generate_stays_in_effect_for_fix(_isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center.")
    session = SkillSession(load_skills().skills)
    provider = ScriptedProvider(
        "SKILLS: burnins",
        ANSWER,
        "DIAGNOSIS:\n- Font missing.\n\nCOMMAND:\nffmpeg -i in.mov out.mov",
    )
    cli._generate_once(provider, request="burn in TC", verbose=False, source_context=None, skills=session)
    failed = cli._FailedRun(command="ffmpeg -i in.mov out.mov", returncode=1, stderr_excerpt="err")
    parsed = cli._interpret_failure(
        provider, failed=failed, request="burn in TC", source_context=None, skills=session
    )
    assert parsed is not None and parsed.command == "ffmpeg -i in.mov out.mov"
    fix_system = provider.systems[2]
    assert "TC bottom center." in fix_system
    assert "Keep house style in the corrected command" in fix_system
    assert len(provider.systems) == 3  # no second ask during the fix


def test_meg_skills_lists_skills_and_scripts_note(_isolated_skills, tmp_path) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center.")
    folder = write_skill(tmp_path / "work" / ".claude" / "skills", "review-copy", "Review copies.", "h264")
    (folder / "scripts").mkdir()

    result = runner.invoke(app, ["skills"])

    assert result.exit_code == 0, result.output
    assert "burnins  (user)" in result.stdout
    assert "review-copy  (project)" in result.stdout
    assert "never runs it" in result.stdout
    assert "go to your AI provider" in result.stdout


def test_meg_skills_show_one(_isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "burnins", "Burn-in placement.", "TC bottom center.")
    result = runner.invoke(app, ["skills", "burnins"])
    assert result.exit_code == 0
    assert "TC bottom center." in result.stdout


def test_meg_skills_unknown_name_fails() -> None:
    result = runner.invoke(app, ["skills", "nope"])
    assert result.exit_code == 1
    assert "No skill named 'nope'" in result.stderr


def test_meg_skills_empty_says_where_it_looks() -> None:
    result = runner.invoke(app, ["skills"])
    assert result.exit_code == 0
    assert "No skills found" in result.stdout
    assert ".agents/skills/" in result.stdout


def test_meg_skills_shows_warnings(_isolated_skills) -> None:
    write_skill(user_skills(_isolated_skills), "broken", "", "body")
    result = runner.invoke(app, ["skills"])
    assert "no description" in result.stderr

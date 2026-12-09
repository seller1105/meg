"""House skills: finding and reading SKILL.md folders, and the ask-then-send flow."""

from __future__ import annotations

from pathlib import Path

import pytest

from meg import skills as skills_mod
from meg.prompt import (
    PromptParseError,
    build_explain_prompt,
    build_generate_prompt,
    build_interpret_prompt,
    build_revise_prompt,
    parse_generate_response,
    parse_skills_request,
)
from meg.skills import (
    Skill,
    SkillFormatError,
    SkillSession,
    complete_with_skills,
    find_project_skill_dirs,
    load_skills,
    parse_skill_md,
)


def write_skill(root: Path, name: str, description: str = "Burn-in conventions.", body: str = "Body.",
                *, front_name: str | None = None, extra: str = "") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    shown = name if front_name is None else front_name
    lines = ["---"]
    if shown:
        lines.append(f"name: {shown}")
    if description:
        lines.append(f"description: {description}")
    if extra:
        lines.append(extra)
    lines += ["---", "", body, ""]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return folder


def make_skill(name: str, description: str = "d", body: str = "b") -> Skill:
    return Skill(name=name, description=description, body=body, folder=Path(name), scope="user")


# --- parse_skill_md ------------------------------------------------------------


def test_parse_reads_plain_and_quoted_values() -> None:
    values, body = parse_skill_md(
        "---\nname: burnins\ndescription: \"Where burn-ins go: TC, filename\"\n---\n\n# Burn-ins\nBottom center.\n"
    )
    assert values == {"name": "burnins", "description": "Where burn-ins go: TC, filename"}
    assert body == "# Burn-ins\nBottom center."


def test_parse_keeps_colon_in_unquoted_value_and_handles_crlf_and_bom() -> None:
    values, _ = parse_skill_md("﻿---\r\nname: x\r\ndescription: Use when: the user wants burn-ins\r\n---\r\nbody")
    assert values["description"] == "Use when: the user wants burn-ins"


def test_parse_block_scalars_and_skips_nested_maps() -> None:
    text = (
        "---\n"
        "name: review\n"
        "description: >\n"
        "  Review copies for clients.\n"
        "  Use when making a review file.\n"
        "metadata:\n"
        "  author: post-house\n"
        "  version: \"1.0\"\n"
        "notes: |\n"
        "  line one\n"
        "  line two\n"
        "---\n"
        "body\n"
    )
    values, body = parse_skill_md(text)
    assert values["description"] == "Review copies for clients. Use when making a review file."
    assert values["notes"] == "line one\nline two"
    assert "author" not in values and values["metadata"] == ""
    assert body == "body"


@pytest.mark.parametrize("text", ["no frontmatter", "---\nname: x\nbody without end"])
def test_parse_rejects_missing_frontmatter(text: str) -> None:
    with pytest.raises(SkillFormatError):
        parse_skill_md(text)


# --- load_skills ---------------------------------------------------------------


def test_no_skill_folders_means_no_skills() -> None:
    result = load_skills()
    assert result.skills == () and result.warnings == ()


def test_loads_user_skills_from_agents_and_claude_folders(_isolated_skills: Path) -> None:
    write_skill(_isolated_skills / ".agents" / "skills", "burnins")
    write_skill(_isolated_skills / ".claude" / "skills", "review-copy", "Review copies.")
    result = load_skills()
    assert [s.name for s in result.skills] == ["burnins", "review-copy"]
    assert all(s.scope == "user" for s in result.skills)
    assert result.get("burnins").body == "Body."


def test_project_skill_replaces_user_skill_of_same_name(_isolated_skills: Path, tmp_path: Path) -> None:
    write_skill(_isolated_skills / ".agents" / "skills", "burnins", body="user version")
    project = tmp_path / "work"
    write_skill(project / ".agents" / "skills", "burnins", body="project version")
    result = load_skills()
    skill = result.get("burnins")
    assert skill.scope == "project" and skill.body == "project version"
    assert result.warnings == ()


def test_same_scope_clash_keeps_agents_folder_and_warns(_isolated_skills: Path) -> None:
    write_skill(_isolated_skills / ".agents" / "skills", "burnins", body="agents")
    write_skill(_isolated_skills / ".claude" / "skills", "burnins", body="claude")
    result = load_skills()
    assert result.get("burnins").body == "agents"
    assert any("already found" in w for w in result.warnings)


def test_project_skills_found_from_a_subfolder(tmp_path: Path) -> None:
    project = tmp_path / "work"
    write_skill(project / ".claude" / "skills", "burnins")
    deep = project / "media" / "day1"
    deep.mkdir(parents=True)
    result = load_skills(deep)
    assert result.get("burnins").scope == "project"


def test_project_search_starting_at_a_file_uses_its_folder(tmp_path: Path) -> None:
    project = tmp_path / "work"
    write_skill(project / ".agents" / "skills", "burnins")
    clip = project / "clip.mov"
    clip.write_bytes(b"")
    assert find_project_skill_dirs(clip) == (project / ".agents" / "skills",)


def test_project_search_stops_at_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    write_skill(home / ".agents" / "skills", "burnins")  # user scope, not a project
    start = home / "jobs" / "show"
    start.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert find_project_skill_dirs(start) == ()


def test_nearest_project_folder_wins(tmp_path: Path) -> None:
    outer = tmp_path / "work"
    inner = outer / "episode"
    write_skill(outer / ".agents" / "skills", "outer-skill")
    write_skill(inner / ".agents" / "skills", "inner-skill")
    names = [s.name for s in load_skills(inner).skills]
    assert names == ["inner-skill"]


def test_skill_without_description_is_skipped(_isolated_skills: Path) -> None:
    write_skill(_isolated_skills / ".agents" / "skills", "empty", description="")
    result = load_skills()
    assert result.skills == ()
    assert any("no description" in w for w in result.warnings)


def test_bad_or_mismatched_names_warn_but_load(_isolated_skills: Path) -> None:
    root = _isolated_skills / ".agents" / "skills"
    write_skill(root, "burnins", front_name="Burn_Ins")
    write_skill(root, "nameless", front_name="")
    result = load_skills()
    assert {s.name for s in result.skills} == {"Burn_Ins", "nameless"}
    joined = "\n".join(result.warnings)
    assert "does not match its folder name" in joined
    assert "lowercase letters" in joined
    assert "using the folder name 'nameless'" in joined


def test_unreadable_frontmatter_is_skipped(_isolated_skills: Path) -> None:
    folder = _isolated_skills / ".agents" / "skills" / "broken"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("just text", encoding="utf-8")
    result = load_skills()
    assert result.skills == ()
    assert any("broken" in w and "skipped" in w for w in result.warnings)


def test_hidden_folders_and_folders_without_skill_md_are_ignored(_isolated_skills: Path) -> None:
    root = _isolated_skills / ".agents" / "skills"
    write_skill(root / ".trash", "old")  # nested and hidden
    (root / "notes").mkdir(parents=True)
    assert load_skills().skills == ()


def test_long_body_is_truncated_with_warning(_isolated_skills: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skills_mod, "MAX_BODY_CHARS", 10)
    write_skill(_isolated_skills / ".agents" / "skills", "long", body="x" * 50)
    result = load_skills()
    assert result.get("long").body == "x" * 10
    assert any("only the start" in w for w in result.warnings)


def test_catalog_is_capped(_isolated_skills: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(skills_mod, "MAX_CATALOG", 2)
    root = _isolated_skills / ".agents" / "skills"
    for name in ("a", "b", "c"):
        write_skill(root, name)
    result = load_skills()
    assert [s.name for s in result.skills] == ["a", "b"]
    assert any("left out: c" in w for w in result.warnings)


def test_scripts_folder_is_noted_and_never_run(_isolated_skills: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = write_skill(_isolated_skills / ".agents" / "skills", "tooling")
    (folder / "scripts").mkdir()
    (folder / "scripts" / "boom.py").write_text("raise SystemExit('ran')", encoding="utf-8")

    def no_spawn(*args: object, **kwargs: object) -> None:
        raise AssertionError("loading a skill must not start a process")

    monkeypatch.setattr("subprocess.Popen", no_spawn)
    monkeypatch.setattr("subprocess.run", no_spawn)
    assert load_skills().get("tooling").has_scripts is True


# --- prompts ---------------------------------------------------------------------


def test_prompts_unchanged_without_skills() -> None:
    plain = build_generate_prompt("convert mkv to mp4")
    assert "House skills" not in plain.system
    assert "House skills" not in build_revise_prompt("r", "ffmpeg -i a b", "f").system
    assert "House skills" not in build_interpret_prompt("ffmpeg -i a b", "err").system


def test_catalog_lists_names_and_descriptions_not_bodies() -> None:
    skill = make_skill("burnins", "Where burn-ins go.", "SECRET BODY")
    system = build_generate_prompt("x", available_skills=[skill]).system
    assert "<available_skills>" in system
    assert "<name>burnins</name><description>Where burn-ins go.</description>" in system
    assert "SECRET BODY" not in system
    assert "SKILLS: <name>, <name>" in system


def test_active_skills_are_sent_in_full_with_precedence_rules() -> None:
    skill = make_skill("burnins", body="TC bottom center, 5% margin.")
    system = build_generate_prompt("x", active_skills=[skill]).system
    assert '<skill name="burnins">\nTC bottom center, 5% margin.\n</skill>' in system
    assert "The user's request wins over a skill" in system
    assert 'House (<skill name>):' in system
    assert "<available_skills>" not in system


def test_revise_and_interpret_take_skills_explain_does_not() -> None:
    skill = make_skill("burnins")
    revise = build_revise_prompt("r", "ffmpeg -i a b", "f", active_skills=[skill]).system
    fix = build_interpret_prompt("ffmpeg -i a b", "err", active_skills=[skill]).system
    assert '<skill name="burnins">' in revise
    assert '<skill name="burnins">' in fix and "Keep house style in the corrected command" in fix
    assert "Keep house style" not in revise
    assert "House skills" not in build_explain_prompt("ffmpeg -i a b").system


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("SKILLS: burnins", ("burnins",)),
        ("SKILLS: burnins, review-copy", ("burnins", "review-copy")),
        ("```\nSKILLS: `burnins`\n```", ("burnins",)),
        ("SKILLS:", ()),
        ("COMMAND:\nffmpeg -i a b\n\nEXPLANATION:\n- x", None),
        ("SKILLS: a\nCOMMAND:\nffmpeg -i a b", None),
    ],
)
def test_parse_skills_request(reply: str, expected: tuple[str, ...] | None) -> None:
    assert parse_skills_request(reply) == expected


# --- SkillSession / complete_with_skills ------------------------------------------


ANSWER = "COMMAND:\nffmpeg -i in.mov out.mov\n\nEXPLANATION:\n- House (burnins): TC bottom center."


class ScriptedProvider:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.replies.pop(0)


def build(active, available):
    return build_generate_prompt("burn in TC", active_skills=active, available_skills=available)


def test_one_call_when_no_skill_applies() -> None:
    provider = ScriptedProvider(ANSWER)
    session = SkillSession([make_skill("burnins")])
    assert complete_with_skills(provider, build, session) == ANSWER
    assert len(provider.calls) == 1
    assert "<available_skills>" in provider.calls[0][0]
    assert session.active == ()


def test_requested_skill_is_sent_and_model_asked_again() -> None:
    skill = make_skill("burnins", body="TC bottom center.")
    provider = ScriptedProvider("SKILLS: burnins", ANSWER)
    session = SkillSession([skill, make_skill("other")])
    seen: list[tuple[Skill, ...]] = []
    raw = complete_with_skills(provider, build, session, on_activate=seen.append)
    assert parse_generate_response(raw).command == "ffmpeg -i in.mov out.mov"
    second_system = provider.calls[1][0]
    assert "TC bottom center." in second_system
    assert "<available_skills>" not in second_system  # the model must answer now
    assert session.active == (skill,)
    assert seen == [(skill,)]


def test_active_skill_stays_in_effect_and_out_of_the_catalog() -> None:
    skill = make_skill("burnins", body="TC bottom center.")
    session = SkillSession([skill, make_skill("other", description="Other work.")])
    session.activate(["burnins"])
    provider = ScriptedProvider(ANSWER)
    complete_with_skills(provider, build, session)
    system = provider.calls[0][0]
    assert "TC bottom center." in system
    assert "<name>other</name>" in system and "<name>burnins</name>" not in system


def test_unknown_skill_names_are_ignored() -> None:
    provider = ScriptedProvider("SKILLS: nope", ANSWER)
    session = SkillSession([make_skill("burnins")])
    assert complete_with_skills(provider, build, session) == ANSWER
    assert session.active == ()
    assert "House skills" not in provider.calls[1][0]


def test_asking_twice_is_a_format_error() -> None:
    provider = ScriptedProvider("SKILLS: burnins", "SKILLS: burnins")
    raw = complete_with_skills(provider, build, SkillSession([make_skill("burnins")]))
    with pytest.raises(PromptParseError):
        parse_generate_response(raw)


def test_no_session_means_no_skills_section() -> None:
    provider = ScriptedProvider(ANSWER)
    complete_with_skills(provider, build, None)
    assert "House skills" not in provider.calls[0][0]


def test_activate_dedupes() -> None:
    session = SkillSession([make_skill("a")])
    assert len(session.activate(["a", "a"])) == 1
    assert session.activate(["a"]) == ()

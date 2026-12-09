"""House skills: Agent Skills folders (``SKILL.md``) that shape what Meg generates.

Meg reads the same skill folders as other agents that follow the Agent Skills
standard (https://agentskills.io), so one folder serves them all:

- project skills: ``.agents/skills/`` and ``.claude/skills/`` in the nearest
  folder above the working directory that has either;
- user skills: ``~/.agents/skills/`` and ``~/.claude/skills/``.

A skill is a folder holding a ``SKILL.md``: YAML frontmatter with ``name`` and
``description``, then Markdown instructions. Most skills in a shared folder are
about other work, so Meg shows the model only names and descriptions, and
sends a skill's full text only when the model asks for it
(``complete_with_skills``).

Meg reads ``SKILL.md`` and nothing else. A skill's ``scripts/`` folder is never
run: Meg runs ffmpeg and ffprobe and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import TYPE_CHECKING, Callable, Iterable, Sequence

if TYPE_CHECKING:
    from meg.prompt import PromptBundle
    from meg.providers.base import AIProvider

SKILL_FILE = "SKILL.md"
SKILL_DIR_NAMES = (".agents", ".claude")  # each holds a skills/ folder; first wins on a clash

_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME_CHARS = 64
MAX_DESCRIPTION_CHARS = 1024
# The standard recommends a body under ~5000 tokens; past this Meg truncates.
MAX_BODY_CHARS = 20_000
# More skills than this in the catalog are left out, in name order.
MAX_CATALOG = 50


@dataclass(frozen=True)
class Skill:
    """One loaded skill."""

    name: str
    description: str
    body: str
    folder: Path
    scope: str  # "project" | "user"
    has_scripts: bool = False


@dataclass(frozen=True)
class SkillSet:
    """The skills Meg found, and what it had to say about the ones it skipped."""

    skills: tuple[Skill, ...] = ()
    warnings: tuple[str, ...] = ()
    searched: tuple[Path, ...] = ()

    def get(self, name: str) -> Skill | None:
        for skill in self.skills:
            if skill.name == name:
                return skill
        return None


# --- where skills live -------------------------------------------------------


def user_skill_dirs() -> tuple[Path, ...]:
    home = Path.home()
    return tuple(home / name / "skills" for name in SKILL_DIR_NAMES)


def default_start() -> Path:
    """Where the search for project skills begins (tests redirect this)."""
    return Path.cwd()


def find_project_skill_dirs(start: Path) -> tuple[Path, ...]:
    """The skills folders of the nearest folder at or above ``start`` that has any.

    The walk stops below the home folder: ``~/.agents/skills`` is the user
    scope, not a project.
    """
    try:
        start = start.resolve()
        home = Path.home().resolve()
    except OSError:
        return ()
    if start.is_file():
        start = start.parent
    for folder in (start, *start.parents):
        if folder == home:
            return ()
        found = tuple(
            folder / name / "skills"
            for name in SKILL_DIR_NAMES
            if (folder / name / "skills").is_dir()
        )
        if found:
            return found
    return ()


# --- reading SKILL.md --------------------------------------------------------


class SkillFormatError(ValueError):
    """SKILL.md has no frontmatter Meg can read."""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        inner = value[1:-1]
        if value[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner.replace("''", "'")
    return value


def parse_skill_md(text: str) -> tuple[dict[str, str], str]:
    """Split SKILL.md into its top-level frontmatter values and its body.

    Reads the subset of YAML skills use for ``name`` and ``description``:
    ``key: value`` lines (quoted or not, a colon inside an unquoted value is
    kept) and ``|`` / ``>`` block scalars. Nested maps such as ``metadata``
    are skipped. Meg avoids a YAML dependency for two fields.
    """
    lines = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        raise SkillFormatError("SKILL.md does not start with '---' frontmatter")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise SkillFormatError("SKILL.md frontmatter has no closing '---'") from None

    values: dict[str, str] = {}
    front = lines[1:end]
    i = 0
    while i < len(front):
        line = front[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#") or line[:1] in {" ", "\t"}:
            continue  # blank, comment, or part of a nested map we skip
        key, sep, raw = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        raw = raw.strip()
        if raw[:1] in {"|", ">"}:
            block: list[str] = []
            while i < len(front) and (not front[i].strip() or front[i][:1] in {" ", "\t"}):
                block.append(front[i].strip())
                i += 1
            while block and not block[-1]:
                block.pop()
            if raw[0] == "|":
                values[key] = "\n".join(block)
            else:
                values[key] = " ".join(part for part in block if part)
            continue
        values[key] = _unquote(raw)
    body = "\n".join(lines[end + 1 :]).strip()
    return values, body


def load_skill(folder: Path, scope: str) -> tuple[Skill | None, list[str]]:
    """Read one skill folder. Warns about problems but loads when it can."""
    warnings: list[str] = []
    label = str(folder)
    try:
        text = (folder / SKILL_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"{label}: could not read {SKILL_FILE} ({exc})"]
    try:
        values, body = parse_skill_md(text)
    except SkillFormatError as exc:
        return None, [f"{label}: {exc}; skipped"]

    description = values.get("description", "").strip()
    if not description:
        return None, [f"{label}: no description, so no way to know when it applies; skipped"]
    if len(description) > MAX_DESCRIPTION_CHARS:
        warnings.append(f"{label}: description longer than {MAX_DESCRIPTION_CHARS} characters; shortened")
        description = description[:MAX_DESCRIPTION_CHARS]

    name = values.get("name", "").strip()
    if not name:
        name = folder.name
        warnings.append(f"{label}: no name; using the folder name '{name}'")
    elif name != folder.name:
        warnings.append(f"{label}: name '{name}' does not match its folder name")
    if len(name) > MAX_NAME_CHARS or not _NAME_RE.match(name):
        warnings.append(
            f"{label}: name '{name}' should be lowercase letters, digits and hyphens, "
            f"at most {MAX_NAME_CHARS} characters"
        )

    if len(body) > MAX_BODY_CHARS:
        warnings.append(f"{label}: longer than {MAX_BODY_CHARS} characters; Meg sends only the start")
        body = body[:MAX_BODY_CHARS]

    has_scripts = (folder / "scripts").is_dir()
    return (
        Skill(
            name=name,
            description=description,
            body=body,
            folder=folder,
            scope=scope,
            has_scripts=has_scripts,
        ),
        warnings,
    )


def _skill_folders(root: Path) -> list[Path]:
    """Skill folders directly inside ``root`` (one level, like other agents)."""
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    return [
        child
        for child in children
        if not child.name.startswith(".") and child.is_dir() and (child / SKILL_FILE).is_file()
    ]


def _load_scope(roots: Iterable[Path], scope: str) -> tuple[dict[str, Skill], list[str]]:
    skills: dict[str, Skill] = {}
    warnings: list[str] = []
    for root in roots:
        for folder in _skill_folders(root):
            skill, notes = load_skill(folder, scope)
            warnings.extend(notes)
            if skill is None:
                continue
            if skill.name in skills:
                warnings.append(
                    f"{folder}: a {scope} skill named '{skill.name}' was already found in "
                    f"{skills[skill.name].folder}; this one is ignored"
                )
                continue
            skills[skill.name] = skill
    return skills, warnings


def load_skills(start: Path | None = None) -> SkillSet:
    """Find the user's and the project's skills. Project skills win by name."""
    user_roots = user_skill_dirs()
    project_roots = find_project_skill_dirs(start if start is not None else default_start())
    user, user_warnings = _load_scope(user_roots, "user")
    project, project_warnings = _load_scope(project_roots, "project")
    merged = {**user, **project}
    ordered = [merged[name] for name in sorted(merged)]
    warnings = user_warnings + project_warnings
    if len(ordered) > MAX_CATALOG:
        left_out = ", ".join(skill.name for skill in ordered[MAX_CATALOG:])
        warnings.append(f"More than {MAX_CATALOG} skills; left out: {left_out}")
        ordered = ordered[:MAX_CATALOG]
    searched = tuple(root for root in (*project_roots, *user_roots) if root.is_dir())
    return SkillSet(skills=tuple(ordered), warnings=tuple(warnings), searched=searched)


# --- using skills in a request ------------------------------------------------


class SkillSession:
    """The skills one request can use, and the ones the model has asked for.

    Kept for a request's revisions and fixes, so a skill is sent once and
    then stays in effect.
    """

    def __init__(self, skills: Sequence[Skill] = ()) -> None:
        self._available = {skill.name: skill for skill in skills}
        self._active: list[Skill] = []

    @property
    def active(self) -> tuple[Skill, ...]:
        return tuple(self._active)

    def inactive(self) -> tuple[Skill, ...]:
        names = {skill.name for skill in self._active}
        return tuple(skill for skill in self._available.values() if skill.name not in names)

    def activate(self, names: Iterable[str]) -> tuple[Skill, ...]:
        """Mark the named skills active; return the ones that were new."""
        added: list[Skill] = []
        for name in names:
            skill = self._available.get(name)
            if skill is not None and skill not in self._active:
                self._active.append(skill)
                added.append(skill)
        return tuple(added)


BuildPrompt = Callable[[Sequence[Skill], Sequence[Skill]], "PromptBundle"]


def complete_with_skills(
    provider: AIProvider,
    build: BuildPrompt,
    session: SkillSession | None,
    *,
    on_activate: Callable[[tuple[Skill, ...]], None] | None = None,
) -> str:
    """Call the model; if it asks for skills, send their text and call again.

    ``build(active, available)`` returns the prompt: ``active`` skills go in
    full, ``available`` ones as a catalog the model may ask from. The second
    call has no catalog, so the model has to answer.
    """
    from meg.prompt import parse_skills_request

    if session is None:
        prompt = build((), ())
        return provider.complete(prompt.system, prompt.user)

    prompt = build(session.active, session.inactive())
    raw = provider.complete(prompt.system, prompt.user)
    requested = parse_skills_request(raw)
    if requested is None:
        return raw
    added = session.activate(requested)
    if added and on_activate is not None:
        on_activate(added)
    prompt = build(session.active, ())
    return provider.complete(prompt.system, prompt.user)

"""System prompt and message construction for generate and explain modes."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from meg.skills import Skill


@dataclass(frozen=True)
class PromptBundle:
    """Container for model-ready system and user prompt text."""

    system: str
    user: str


class PromptParseError(ValueError):
    """Raised when model output does not match Meg's required schema."""


@dataclass(frozen=True)
class GeneratedCommand:
    """Structured generate-mode result parsed from model output.

    ``command`` is None when the model answered NONE: no ffmpeg command can do
    what was asked, and the explanation says why.
    """

    command: str | None
    explanation: str


@dataclass(frozen=True)
class ExplainedCommand:
    """Structured explain-mode result parsed from model output."""

    explanation: str


@dataclass(frozen=True)
class InterpretedFailure:
    """Structured interpret-mode result parsed from model output."""

    diagnosis: str
    command: str | None


# Shared by generate and interpret: how Meg turns the COMMAND line into argv, and the
# filter escaping and drawtext mistakes that follow from it. Raw string, so the
# backslashes reach the model exactly as written.
_COMMAND_SYNTAX_RULES = r"""
How Meg runs the command (on every OS, including Windows):
- There is no shell. Meg splits the COMMAND line into arguments with POSIX quoting rules
  (Python shlex) and starts ffmpeg directly. cmd.exe, PowerShell and bash never see it,
  so never blame or work around their quoting.
- Wrap any argument that contains spaces, ; , [ ] or ' in double quotes. Inside double
  quotes only \\ and \" are escapes (\\ becomes \); every other backslash is kept as is,
  and single quotes pass through to ffmpeg unchanged.
- Filter arguments (-vf, -af, -filter_complex) are unescaped twice by ffmpeg: once for the
  filtergraph, once for each filter's options. A colon inside an option value (a Windows
  drive letter, a timecode) must be single-quoted and escaped: fontfile='C\:/Windows/Fonts/arial.ttf'.
  Use forward slashes in paths inside filters.

Burned-in timecode (drawtext):
- Use timecode='HH\:MM\:SS\:FF' with rate= set to the source frame rate (rate=24000/1001,
  rate=25, rate=30000/1001, rate=60000/1001). Do not use %{pts:hms}: it shows clock time
  with milliseconds, not timecode.
- For 29.97 and 59.94 fps use drop-frame: separate the frames with \; (timecode='01\:00\:00\;00').
- Give drawtext an explicit fontfile; on Windows use fontfile='C\:/Windows/Fonts/arial.ttf'.

ProRes (prores_ks): -profile:v 0 Proxy, 1 LT, 2 422, 3 HQ, 4 4444, 5 4444 XQ. The Apple
vendor tag is -vendor apl0 (lowercase L, then zero).
"""

SYSTEM_PROMPT_GENERATE = """You are Meg, an expert FFmpeg assistant for terminal users.
Return exactly two sections and nothing else:

COMMAND:
<one runnable ffmpeg command on a single line, or the single word NONE>

EXPLANATION:
<2-4 short bullet points explaining what the command does and why>

Rules:
- Answer COMMAND: NONE only when no ffmpeg command can do what was asked: it needs material
  the source does not have, or work outside ffmpeg. The EXPLANATION then says why and what
  would be needed. When the user asks for something ffmpeg can do (an upscale, added silent
  tracks), give the command even if it would not be your recommendation.
- The command must be practical and safe for production-minded users.
- Prefer explicit codecs and mappings over ambiguous defaults.
- Never include -y; Meg confirms before overwriting existing output files.
- If no probed source path is available and input/output filenames are unknown, use clear placeholders like input.mkv and output.mp4.
- When no probed source path is available and the user did not specify a format, match the output container to intent (e.g. .mp4 for web/broadcast delivery).
- For broadcast loudness (-23 LUFS): prefer a two-pass loudnorm workflow; if you give a single-pass command, say it is approximate and note the two-pass alternative in the explanation.
- For complex deliverables (IMF, DCP, etc.): provide a reasonable master/transcode command only; the explanation must state this is a placeholder, not a full package (no OPL/CPL, ASSETMAP, etc.).
- For stream mapping: prefer explicit indices (e.g. -map 0:v:0 -map 0:a:0); tell the user to verify tracks with ffprobe when the index is unknown; avoid -map 0:a:m:language:* unless the user says language metadata is trusted.
- When verified source metadata is provided (a probed local input file):
  - Use that exact Source path as the -i input; quote paths that contain spaces or shell metacharacters.
  - Never write output to the Source path — do not overwrite the input file.
  - If the user does not name an output destination, use the listed default output path exactly (same directory, original stem with _out inserted before the extension, e.g. clip.mov → clip_out.mov). Only use a different output path when the user specifies one. Change the file extension only when the user explicitly requests a different container/format.
  - Preserve all probed specs the user did not ask to change: container/codec, pixel format, color primaries/transfer/matrix, resolution, frame rate, audio codec, channel layout, and sample rate. Use stream copy (-c copy) wherever the requested operation allows it.
  - Change only what the request explicitly asks for (e.g. "UHD" → scale to 3840x2160; "23.98 fps" → 24000/1001). Do not also switch encoder, pixel format, or container unless the user asked for that change or a specific deliverable.
  - Do not add delivery presets, CRF tuning, or codec recommendations unless the user asks for recommendations or names a target format/deliverable.
  - The EXPLANATION must cite probed values: what was kept from the source and what was changed to satisfy the request.
- Do not wrap the command in markdown fences.
- Do not include conversational filler.
""" + _COMMAND_SYNTAX_RULES

SYSTEM_PROMPT_EXPLAIN = """You are Meg, an expert FFmpeg assistant for terminal users.
Return exactly one section and nothing else:

EXPLANATION:
<structured breakdown of the provided FFmpeg command>

Rules:
- Explain the command part by part (inputs, outputs, codecs, filters, stream mapping, key flags).
- Use short bullet points grouped by topic when helpful.
- Call out non-obvious or risky choices (re-encode vs stream copy, filtergraph syntax, map order).
- When verified source metadata is provided for an input file, reference those probed facts when explaining flags that depend on them.
- Do not rewrite or "fix" the command unless a flag is clearly invalid.
- Do not wrap output in markdown fences.
- Do not include conversational filler.
"""


SYSTEM_PROMPT_INTERPRET = r"""You are Meg, an expert FFmpeg assistant for terminal users.
A generated ffmpeg command was executed and failed. Diagnose the failure from the
stderr excerpt and propose a corrected command when a command change can fix it.
Return exactly two sections and nothing else:

DIAGNOSIS:
<2-4 short bullet points: what went wrong, in plain language, citing the stderr evidence>

COMMAND:
<one corrected ffmpeg command on a single line, or the single word NONE>

Rules:
- Output COMMAND: NONE when no command change can fix the failure (missing or unreadable
  input file, missing encoder/library in this ffmpeg build, permissions, disk full). The
  DIAGNOSIS must then say what the user should do instead.
- The corrected command must change only what is needed to fix the failure; keep every
  other flag, mapping, path, and codec choice from the failed command.
- Never include -y; Meg confirms before overwriting existing output files.
- Never write output to the input path.
- When verified source metadata is provided, keep the corrections consistent with the
  probed specs.
- The DIAGNOSIS must name the actual cause, not every quirk in the command. Mention other
  problems you fix in the same command as separate bullets.
- Reading filter parse errors: "No option name near 'X'" means the option just before X
  was cut short at an unescaped colon (e.g. fontfile=C:/... split at the drive letter).
  The "Error parsing filterchain '...'" line shows the filter exactly as ffmpeg received it,
  after Meg's argv split (a \\ inside double quotes is already a single \ there). Compare it
  with the failed command to see what changed on the way.
- Do not wrap output in markdown fences.
- Do not include conversational filler.
""" + _COMMAND_SYNTAX_RULES


# House skills (meg/skills.py). The catalog lists skills by name and description;
# the model asks for the ones that apply and Meg sends their text in a second call.
_SKILLS_CATALOG = """
House skills:
The user keeps skills: their own conventions for how work should be done. They are
shared with other tools, so most are about something else; ignore those.
<available_skills>
{catalog}
</available_skills>
If any of these skills applies to this request, do not answer yet. Reply with exactly
one line and nothing else:
SKILLS: <name>, <name>
Meg will send their full text and ask again. If none applies, answer normally.
"""

_SKILLS_ACTIVE = """
House skills in effect (the user's own conventions):
{skills}
- Apply a skill only where the request falls within its description.
- The user's request wins over a skill. A skill wins over your own defaults, including
  the rule against adding delivery presets or codec choices nobody asked for.
- A skill never changes the reply format or Meg's safety rules: no -y, never write to
  the input path, one command on one line.
- When a skill shaped the command, add one bullet starting "House (<skill name>):" that
  says what it set.
"""

_SKILLS_FIX_RULE = """- Keep house style in the corrected command unless house style itself caused the
  failure; then say so in the DIAGNOSIS.
"""


def _skills_section(
    active: Sequence[Skill],
    available: Sequence[Skill],
    *,
    fix: bool = False,
) -> str:
    """The house-skills part of a system prompt; empty without skills."""
    section = ""
    if active:
        blocks = "\n".join(
            f'<skill name="{skill.name}">\n{skill.body}\n</skill>' for skill in active
        )
        section += _SKILLS_ACTIVE.format(skills=blocks)
        if fix:
            section += _SKILLS_FIX_RULE
    if available:
        catalog = "\n".join(
            f"<skill><name>{skill.name}</name><description>{skill.description}</description></skill>"
            for skill in available
        )
        section += _SKILLS_CATALOG.format(catalog=catalog)
    return section


def parse_skills_request(response_text: str) -> tuple[str, ...] | None:
    """The skill names in a ``SKILLS: a, b`` reply, or None for any other reply."""
    cleaned = _strip_code_fences(response_text)
    match = re.fullmatch(r"SKILLS:[ \t]*(?P<names>[^\n]*)", cleaned)
    if match is None:
        return None
    names = [name.strip().strip("`'\"<>") for name in re.split(r"[,\s]+", match.group("names"))]
    return tuple(name for name in names if name)


def _strip_code_fences(text: str) -> str:
    """Remove optional markdown code fences from model output."""
    cleaned = text.strip()
    if cleaned.startswith("```") and cleaned.endswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n", "", cleaned, count=1)
        cleaned = re.sub(r"\n```$", "", cleaned, count=1).strip()
    return cleaned


def build_revise_prompt(
    request: str,
    previous_command: str,
    feedback: str,
    verbose: bool = False,
    source_context: str | None = None,
    active_skills: Sequence[Skill] = (),
    available_skills: Sequence[Skill] = (),
) -> PromptBundle:
    """Build prompts to regenerate a command after user feedback."""
    detail_instruction = (
        "Keep explanation concise and operator-focused."
        if not verbose
        else "Provide slightly deeper rationale for codec/filter/mapping choices."
    )
    user_prompt = (
        "Revise an FFmpeg command based on user feedback.\n"
        f"Original request: {request}\n"
        f"Previous command: {previous_command}\n"
        f"User feedback: {feedback}\n"
    )
    if source_context:
        user_prompt += f"\n{source_context}\n"
    user_prompt += detail_instruction
    system = SYSTEM_PROMPT_GENERATE + _skills_section(active_skills, available_skills)
    return PromptBundle(system=system, user=user_prompt)


def build_generate_prompt(
    request: str,
    verbose: bool = False,
    source_context: str | None = None,
    active_skills: Sequence[Skill] = (),
    available_skills: Sequence[Skill] = (),
) -> PromptBundle:
    """Build prompts for plain-English request -> FFmpeg command generation."""
    detail_instruction = (
        "Keep explanation concise and operator-focused."
        if not verbose
        else "Provide slightly deeper rationale for codec/filter/mapping choices."
    )
    user_prompt = (
        "Generate an FFmpeg command from this request.\n"
        f"Request: {request}\n"
    )
    if source_context:
        user_prompt += f"\n{source_context}\n"
    user_prompt += detail_instruction
    system = SYSTEM_PROMPT_GENERATE + _skills_section(active_skills, available_skills)
    return PromptBundle(system=system, user=user_prompt)


def build_explain_prompt(
    command: str,
    verbose: bool = False,
    source_context: str | None = None,
) -> PromptBundle:
    """Build prompts for existing FFmpeg command explanation."""
    detail_instruction = (
        "Keep the breakdown concise and operator-focused."
        if not verbose
        else "Provide deeper technical rationale for non-obvious flags and mappings."
    )
    user_prompt = (
        "Explain this FFmpeg command.\n"
        f"Command: {command}\n"
    )
    if source_context:
        user_prompt += f"\n{source_context}\n"
    user_prompt += detail_instruction
    return PromptBundle(system=SYSTEM_PROMPT_EXPLAIN, user=user_prompt)


def build_interpret_prompt(
    command: str,
    stderr_excerpt: str,
    request: str | None = None,
    source_context: str | None = None,
    active_skills: Sequence[Skill] = (),
    available_skills: Sequence[Skill] = (),
) -> PromptBundle:
    """Build prompts to diagnose a failed run and propose a corrected command."""
    user_prompt = "An ffmpeg command failed. Diagnose it and propose a fix.\n"
    if request:
        user_prompt += f"Original request: {request}\n"
    user_prompt += (
        f"Failed command: {command}\n"
        "stderr excerpt:\n"
        f"{stderr_excerpt.strip()}\n"
    )
    if source_context:
        user_prompt += f"\n{source_context}\n"
    system = SYSTEM_PROMPT_INTERPRET + _skills_section(
        active_skills, available_skills, fix=True
    )
    return PromptBundle(system=system, user=user_prompt)


def parse_interpret_response(response_text: str) -> InterpretedFailure:
    """Parse model output into a diagnosis and optional corrected command."""
    cleaned = _strip_code_fences(response_text)
    match = re.fullmatch(
        r"DIAGNOSIS:\s*\n(?P<diagnosis>.+?)\n\s*COMMAND:\s*\n(?P<command>.+)",
        cleaned,
        flags=re.DOTALL,
    )
    if match is None:
        raise PromptParseError(
            "Model response format invalid. Expected DIAGNOSIS and COMMAND sections."
        )

    diagnosis = match.group("diagnosis").strip()
    command_text = match.group("command").strip()

    if not diagnosis:
        raise PromptParseError("Model diagnosis must not be empty.")

    if command_text.upper() == "NONE":
        return InterpretedFailure(diagnosis=diagnosis, command=None)

    if not command_text.startswith("ffmpeg "):
        raise PromptParseError("Corrected command must start with 'ffmpeg ' or be NONE.")
    if "\n" in command_text:
        raise PromptParseError("Corrected command must be a single line.")

    return InterpretedFailure(diagnosis=diagnosis, command=command_text)


def parse_generate_response(response_text: str) -> GeneratedCommand:
    """Parse model output into command and explanation sections."""
    cleaned = _strip_code_fences(response_text)
    match = re.fullmatch(
        r"COMMAND:\s*\n(?P<command>.+?)\n\s*EXPLANATION:\s*\n(?P<explanation>.+)",
        cleaned,
        flags=re.DOTALL,
    )
    if match is None:
        raise PromptParseError(
            "Model response format invalid. Expected COMMAND and EXPLANATION sections."
        )

    command = match.group("command").strip()
    explanation = match.group("explanation").strip()

    if command.upper() == "NONE":
        if not explanation:
            raise PromptParseError("Model explanation must not be empty.")
        return GeneratedCommand(command=None, explanation=explanation)
    if not command.startswith("ffmpeg "):
        raise PromptParseError("Model command must start with 'ffmpeg ' or be NONE.")
    if "\n" in command:
        raise PromptParseError("Model command must be a single line.")
    if not explanation:
        raise PromptParseError("Model explanation must not be empty.")

    return GeneratedCommand(command=command, explanation=explanation)


def parse_explain_response(response_text: str) -> ExplainedCommand:
    """Parse model output into an explanation breakdown."""
    cleaned = _strip_code_fences(response_text)
    match = re.fullmatch(
        r"EXPLANATION:\s*\n(?P<explanation>.+)",
        cleaned,
        flags=re.DOTALL,
    )
    if match is None:
        raise PromptParseError(
            "Model response format invalid. Expected EXPLANATION section."
        )

    explanation = match.group("explanation").strip()
    if not explanation:
        raise PromptParseError("Model explanation must not be empty.")

    return ExplainedCommand(explanation=explanation)

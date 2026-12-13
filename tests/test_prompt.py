"""Tests for prompt construction and response parsing."""

from __future__ import annotations

import pytest

from meg.prompt import (
    PromptParseError,
    build_explain_prompt,
    build_generate_prompt,
    build_revise_prompt,
    parse_explain_response,
    parse_generate_response,
)


def test_build_generate_prompt_includes_request() -> None:
    bundle = build_generate_prompt("convert mkv to mp4")
    assert "Request: convert mkv to mp4" in bundle.user
    assert "COMMAND:" in bundle.system
    assert "EXPLANATION:" in bundle.system


def test_build_generate_prompt_verbose_changes_detail_instruction() -> None:
    concise = build_generate_prompt("convert mkv to mp4", verbose=False)
    detailed = build_generate_prompt("convert mkv to mp4", verbose=True)
    assert "concise and operator-focused" in concise.user
    assert "deeper rationale" in detailed.user


def test_build_generate_prompt_includes_source_context() -> None:
    context = "Verified source metadata\nSource: clip.mov\n  video[0]: h264, 1920x1080"
    bundle = build_generate_prompt("scale clip.mov to 720p", source_context=context)
    assert "Verified source metadata" in bundle.user
    assert "1920x1080" in bundle.user
    assert "scale clip.mov to 720p" in bundle.user


def test_build_revise_prompt_includes_feedback_and_previous_command() -> None:
    bundle = build_revise_prompt(
        request="convert mkv to mp4",
        previous_command="ffmpeg -i input.mkv -c copy output.mp4",
        feedback="re-encode video to h264 crf 18",
    )
    assert "Original request: convert mkv to mp4" in bundle.user
    assert "Previous command: ffmpeg -i input.mkv -c copy output.mp4" in bundle.user
    assert "User feedback: re-encode video to h264 crf 18" in bundle.user


def test_system_prompt_preserves_probed_source_defaults() -> None:
    from meg.prompt import SYSTEM_PROMPT_GENERATE

    assert "Never write output to the Source path" in SYSTEM_PROMPT_GENERATE
    assert "clip.mov → clip_out.mov" in SYSTEM_PROMPT_GENERATE
    assert "Preserve all probed specs" in SYSTEM_PROMPT_GENERATE
    assert "Do not add delivery presets" in SYSTEM_PROMPT_GENERATE


def test_parse_generate_response_happy_path() -> None:
    parsed = parse_generate_response(
        "\n".join(
            [
                "COMMAND:",
                "ffmpeg -i input.mkv -c:v libx264 -c:a aac output.mp4",
                "EXPLANATION:",
                "- Encodes video with H.264 for compatibility.",
                "- Encodes audio as AAC for MP4 container support.",
            ]
        )
    )
    assert parsed.command.startswith("ffmpeg -i input.mkv")
    assert "H.264" in parsed.explanation


def test_parse_generate_response_accepts_code_fenced_payload() -> None:
    parsed = parse_generate_response(
        "\n".join(
            [
                "```text",
                "COMMAND:",
                "ffmpeg -i input.mkv -c:v libx264 -c:a aac output.mp4",
                "EXPLANATION:",
                "- Encodes video with H.264 for compatibility.",
                "```",
            ]
        )
    )
    assert parsed.command == "ffmpeg -i input.mkv -c:v libx264 -c:a aac output.mp4"


def test_parse_generate_response_requires_sections() -> None:
    with pytest.raises(PromptParseError, match="Expected COMMAND and EXPLANATION"):
        parse_generate_response("ffmpeg -i input.mkv output.mp4")


def test_parse_generate_response_requires_ffmpeg_prefix() -> None:
    with pytest.raises(PromptParseError, match="must start with 'ffmpeg '"):
        parse_generate_response(
            "\n".join(
                [
                    "COMMAND:",
                    "python script.py",
                    "EXPLANATION:",
                    "- Not an ffmpeg command.",
                ]
            )
        )


def test_system_prompt_forbids_blind_y() -> None:
    from meg.prompt import SYSTEM_PROMPT_GENERATE

    assert "Never include -y" in SYSTEM_PROMPT_GENERATE


def test_generate_and_interpret_prompts_explain_command_splitting() -> None:
    from meg.prompt import SYSTEM_PROMPT_GENERATE, SYSTEM_PROMPT_INTERPRET

    for system in (SYSTEM_PROMPT_GENERATE, SYSTEM_PROMPT_INTERPRET):
        assert "There is no shell" in system
        assert r"fontfile='C\:/Windows/Fonts/arial.ttf'" in system
        assert r"timecode='01\:00\:00\;00'" in system
        assert "-vendor apl0" in system
    assert "No option name near" in SYSTEM_PROMPT_INTERPRET


def test_prompt_filter_examples_reach_ffmpeg_unchanged() -> None:
    # The prompt teaches these spellings; they must survive Meg's argv split as written.
    from meg.exec import parse_command_line

    vf = r"drawtext=fontfile='C\:/Windows/Fonts/arial.ttf':timecode='01\:00\:00\;00':rate=60000/1001"
    argv = parse_command_line(f'ffmpeg -i "in put.mov" -vf "{vf}" out.mov').argv
    assert argv[4] == vf
    # And the prompt's warning holds: a doubled backslash inside double quotes collapses.
    argv = parse_command_line(r'ffmpeg -vf "drawtext=fontfile=C\\:/x.ttf" out.mov').argv
    assert argv[2] == r"drawtext=fontfile=C\:/x.ttf"


def test_build_explain_prompt_includes_command() -> None:
    bundle = build_explain_prompt("ffmpeg -i input.mp4 -c copy output.mp4")
    assert "Command: ffmpeg -i input.mp4 -c copy output.mp4" in bundle.user
    assert "EXPLANATION:" in bundle.system


def test_build_explain_prompt_verbose_changes_detail_instruction() -> None:
    concise = build_explain_prompt("ffmpeg -i input.mp4 -c copy output.mp4", verbose=False)
    detailed = build_explain_prompt("ffmpeg -i input.mp4 -c copy output.mp4", verbose=True)
    assert "concise and operator-focused" in concise.user
    assert "deeper technical rationale" in detailed.user


def test_parse_explain_response_happy_path() -> None:
    parsed = parse_explain_response(
        "\n".join(
            [
                "EXPLANATION:",
                "- `-i input.mp4` sets the input file.",
                "- `-c copy` remuxes streams without re-encoding.",
            ]
        )
    )
    assert "remuxes streams" in parsed.explanation


def test_parse_explain_response_accepts_code_fenced_payload() -> None:
    parsed = parse_explain_response(
        "\n".join(
            [
                "```text",
                "EXPLANATION:",
                "- `-i input.mp4` sets the input file.",
                "```",
            ]
        )
    )
    assert "input file" in parsed.explanation


def test_parse_explain_response_requires_section() -> None:
    with pytest.raises(PromptParseError, match="Expected EXPLANATION"):
        parse_explain_response("This is not structured output.")


def test_parse_generate_response_requires_single_line_command() -> None:
    with pytest.raises(PromptParseError, match="single line"):
        parse_generate_response(
            "\n".join(
                [
                    "COMMAND:",
                    "ffmpeg -i input.mkv \\",
                    "-c:v libx264 output.mp4",
                    "EXPLANATION:",
                    "- Multi-line command should fail parser.",
                ]
            )
        )


def test_parse_generate_response_accepts_none() -> None:
    parsed = parse_generate_response(
        "\n".join(
            [
                "COMMAND:",
                "NONE",
                "EXPLANATION:",
                "- This needs a native UHD source; the file is HD.",
            ]
        )
    )
    assert parsed.command is None
    assert "native UHD source" in parsed.explanation


def test_parse_generate_response_none_needs_an_explanation() -> None:
    with pytest.raises(PromptParseError):
        parse_generate_response("COMMAND:\nNONE\nEXPLANATION:\n   ")


def test_generate_prompt_allows_none_only_when_ffmpeg_cannot() -> None:
    from meg.prompt import SYSTEM_PROMPT_GENERATE

    assert "or the single word NONE" in SYSTEM_PROMPT_GENERATE
    assert "Answer COMMAND: NONE only when no ffmpeg command can do what was asked" in (
        SYSTEM_PROMPT_GENERATE
    )

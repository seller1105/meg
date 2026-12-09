"""meg setup: add an API key, check it, and save it to ~/.meg/.env."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from meg.cli import app
from meg.config import ConfigError, save_api_key

runner = CliRunner()


@pytest.fixture(autouse=True)
def _clean_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    # save_api_key also sets the variable for this process; monkeypatch puts it back.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setattr("meg.cli._stdin_is_interactive", lambda: True)


class _Provider:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.verified = 0

    def verify(self) -> None:
        self.verified += 1
        if self.error is not None:
            raise self.error


def _use(monkeypatch: pytest.MonkeyPatch, provider: _Provider) -> list[tuple[str, str]]:
    asked: list[tuple[str, str]] = []

    def factory(name: str, key: str) -> _Provider:
        asked.append((name, key))
        return provider

    monkeypatch.setattr("meg.cli.provider_for_key", factory)
    return asked


def test_setup_checks_and_saves_the_key(monkeypatch, _isolated_api_key_file: Path) -> None:
    provider = _Provider()
    asked = _use(monkeypatch, provider)

    result = runner.invoke(app, ["setup"], input="\nsk-ant-test-123\n")

    assert result.exit_code == 0, result.output
    assert asked == [("anthropic", "sk-ant-test-123")]  # blank answer: Anthropic
    assert provider.verified == 1
    assert "platform.claude.com/settings/keys" in result.stdout
    assert "sk-ant-test-123" not in result.stdout  # never echoed
    assert _isolated_api_key_file.read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=sk-ant-test-123\n"
    assert "Saved to" in result.stdout and "meg " in result.stdout


def test_setup_with_provider_option_does_not_ask(monkeypatch, _isolated_api_key_file: Path) -> None:
    asked = _use(monkeypatch, _Provider())

    result = runner.invoke(app, ["setup", "--provider", "openai"], input="sk-open\n")

    assert result.exit_code == 0, result.output
    assert asked == [("openai", "sk-open")]
    assert "platform.openai.com/api-keys" in result.stdout
    assert "OPENAI_API_KEY=sk-open" in _isolated_api_key_file.read_text(encoding="utf-8")


def test_a_rejected_key_is_not_saved_unless_asked(monkeypatch, _isolated_api_key_file: Path) -> None:
    _use(monkeypatch, _Provider(RuntimeError("Error code: 401 - invalid x-api-key")))

    refused = runner.invoke(app, ["setup", "--provider", "anthropic"], input="sk-bad\n\n")
    assert refused.exit_code == 1
    assert "API authentication failed" in refused.stderr
    assert "Nothing was saved." in refused.stdout
    assert not _isolated_api_key_file.exists()

    kept = runner.invoke(app, ["setup", "--provider", "anthropic"], input="sk-offline\ny\n")
    assert kept.exit_code == 0
    assert "ANTHROPIC_API_KEY=sk-offline" in _isolated_api_key_file.read_text(encoding="utf-8")


def test_setup_needs_a_terminal(monkeypatch) -> None:
    monkeypatch.setattr("meg.cli._stdin_is_interactive", lambda: False)
    result = runner.invoke(app, ["setup"])
    assert result.exit_code == 2
    assert "run it in a terminal" in result.stderr


def test_setup_rejects_an_unknown_provider() -> None:
    result = runner.invoke(app, ["setup", "--provider", "gemini"])
    assert result.exit_code == 2


def test_save_replaces_only_its_own_line(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=old-openai\nexport ANTHROPIC_API_KEY=old\nMEG_PROVIDER=anthropic\n", encoding="utf-8")

    assert save_api_key("anthropic", "new-key", path=env) == env

    assert env.read_text(encoding="utf-8").splitlines() == [
        "OPENAI_API_KEY=old-openai", "MEG_PROVIDER=anthropic", "ANTHROPIC_API_KEY=new-key",
    ]


@pytest.mark.parametrize("key", ["", "two words", 'quo"te', "hash#"])
def test_save_refuses_things_that_are_not_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(ConfigError):
        save_api_key("anthropic", key, path=tmp_path / ".env")


def test_missing_key_message_points_to_setup(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("MEG_PROVIDER", raising=False)
    result = runner.invoke(app, ["convert mkv to mp4"])
    assert result.exit_code == 1
    assert "meg setup" in result.stderr

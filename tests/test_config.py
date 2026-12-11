"""Settings come from the shell and from a git-ignored .env file; the shell wins."""

from __future__ import annotations

import os
import subprocess

import pytest

from app.config import PROJECT_ROOT, Settings, load_env_file

_NAMES = (
    "LOSS_DESK_ASSISTANT",
    "LOSS_DESK_MODEL",
    "LOSS_DESK_PORT",
    "LOSS_DESK_SEED",
    "LOSS_DESK_MODEL_TIMEOUT",
    "LOSS_DESK_MODEL_MAX_TOKENS",
    "AWS_REGION",
    "AWS_DEFAULT_REGION",
    "AWS_BEARER_TOKEN_BEDROCK",
    "AWS_ACCESS_KEY_ID",
    "AWS_PROFILE",
)


@pytest.fixture
def clean_env(monkeypatch):
    # setenv first so monkeypatch restores the original state, including whatever the loader
    # writes into os.environ during the test.
    for name in _NAMES:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)
    return monkeypatch


def test_env_file_fills_settings(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text(
        "# demo settings\n"
        "LOSS_DESK_ASSISTANT=bedrock\n"
        'LOSS_DESK_MODEL="us.amazon.nova-pro-v1:0"\n'
        "LOSS_DESK_PORT=9000  # a comment\n"
        "export AWS_REGION=us-east-1\n"
        "AWS_PROFILE=demo-profile\n"
        "AWS_BEARER_TOKEN_BEDROCK=\n",
        encoding="utf-8",
    )
    settings = Settings.from_env(env_file=env)
    assert settings.assistant_mode == "bedrock"
    assert settings.assistant_model == "us.amazon.nova-pro-v1:0"
    assert settings.port == 9000
    assert os.environ["AWS_REGION"] == "us-east-1"
    # A blank line in .env never sets an empty credential.
    assert "AWS_BEARER_TOKEN_BEDROCK" not in os.environ


def test_bedrock_mode_without_a_key_fails_at_boot(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text("LOSS_DESK_ASSISTANT=bedrock\nAWS_REGION=us-west-2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="AWS_BEARER_TOKEN_BEDROCK"):
        Settings.from_env(env_file=env)


def test_bedrock_mode_without_a_region_fails_at_boot(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text("LOSS_DESK_ASSISTANT=bedrock\nAWS_PROFILE=demo-profile\n", encoding="utf-8")
    with pytest.raises(ValueError, match="AWS_REGION"):
        Settings.from_env(env_file=env)


def test_auto_mode_without_a_key_still_boots_and_falls_back(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text("LOSS_DESK_ASSISTANT=auto\n", encoding="utf-8")
    assert Settings.from_env(env_file=env).assistant_mode == "auto"


def test_model_timeout_and_answer_room_are_set_on_purpose(tmp_path, clean_env):
    defaults = Settings.from_env(env_file=None)
    assert defaults.model_timeout_seconds == 30.0
    assert defaults.model_max_tokens == 1000
    env = tmp_path / ".env"
    env.write_text(
        "LOSS_DESK_MODEL_TIMEOUT=12.5\nLOSS_DESK_MODEL_MAX_TOKENS=600\n", encoding="utf-8"
    )
    settings = Settings.from_env(env_file=env)
    assert settings.model_timeout_seconds == 12.5
    assert settings.model_max_tokens == 600


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOSS_DESK_MODEL_TIMEOUT", "0"),
        ("LOSS_DESK_MODEL_TIMEOUT", "soon"),
        ("LOSS_DESK_MODEL_MAX_TOKENS", "-5"),
        ("LOSS_DESK_MODEL_MAX_TOKENS", "1.5"),
    ],
)
def test_invalid_model_limits_fail_at_boot(clean_env, name, value):
    clean_env.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        Settings.from_env(env_file=None)


def test_shell_values_win_over_the_env_file(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text("LOSS_DESK_ASSISTANT=bedrock\n", encoding="utf-8")
    clean_env.setenv("LOSS_DESK_ASSISTANT", "local")
    assert load_env_file(env) == []
    assert Settings.from_env(env_file=env).assistant_mode == "local"


def test_loader_reports_names_only(tmp_path, clean_env):
    env = tmp_path / ".env"
    env.write_text("AWS_BEARER_TOKEN_BEDROCK=test-only-not-a-real-key\n", encoding="utf-8")
    assert load_env_file(env) == ["AWS_BEARER_TOKEN_BEDROCK"]


def test_missing_env_file_is_fine(tmp_path, clean_env):
    assert load_env_file(tmp_path / "nope.env") == []
    assert Settings.from_env(env_file=None).assistant_mode == "auto"


def test_an_invalid_mode_is_a_clear_error(tmp_path, clean_env):
    clean_env.setenv("LOSS_DESK_ASSISTANT", "claude")
    with pytest.raises(ValueError, match="LOSS_DESK_ASSISTANT"):
        Settings.from_env(env_file=None)


def test_example_is_committed_and_env_is_ignored():
    example = PROJECT_ROOT / ".env.example"
    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    # The template carries names only: no real key ever goes in it.
    assert "AWS_BEARER_TOKEN_BEDROCK=\n" in text
    assert "AB" + "SK" not in text  # the Bedrock key prefix, split so scanners do not flag it
    ignored = subprocess.run(  # noqa: S603
        ["git", "check-ignore", "-q", ".env"],  # noqa: S607
        cwd=PROJECT_ROOT,
        check=False,
    )
    assert ignored.returncode == 0
    kept = subprocess.run(  # noqa: S603
        ["git", "check-ignore", "-q", ".env.example"],  # noqa: S607
        cwd=PROJECT_ROOT,
        check=False,
    )
    assert kept.returncode == 1


def test_show_config_reports_the_key_only_as_present(clean_env):
    from scripts.show_config import describe

    fake_key = "test-only-not-a-real-key-123"
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", fake_key)
    clean_env.setenv("LOSS_DESK_ASSISTANT", "bedrock")
    clean_env.setenv("AWS_REGION", "us-west-2")
    output = "\n".join(describe(env_file=None))  # never read the real .env in tests
    assert fake_key not in output
    assert "Bedrock API key:    set (hidden)" in output
    assert "answers come from Amazon Bedrock" in output


def test_show_config_explains_a_bedrock_setup_that_will_not_start(clean_env):
    from scripts.show_config import describe

    clean_env.setenv("LOSS_DESK_ASSISTANT", "bedrock")
    output = "\n".join(describe(env_file=None))
    assert "the app will not start" in output
    assert "AWS_BEARER_TOKEN_BEDROCK" in output

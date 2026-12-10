"""Tests for config.toml parsing and validation."""

from pathlib import Path

import pytest

import settings as settings_module
from settings import ConfigError, load_settings


def test_example_config_matches_shipped_defaults():
    example = Path(settings_module.PROJECT_ROOT) / "config.example.toml"
    loaded = load_settings(example, Path("/nonexistent/.env"))

    assert len(loaded.feeds) == 22
    assert loaded.feeds[0].name == "Emerging Infectious Diseases"
    assert loaded.feeds[-1].name == "PNAS"
    assert "influenza" in loaded.keywords
    assert loaded.general.timezone == "Asia/Singapore"
    assert loaded.general.database == "journalbrief.db"
    assert loaded.general.log_file == "journalbrief.log"
    assert loaded.proxy.cookie_ttl_hours == 24
    assert loaded.schedule.time == "08:00"
    assert loaded.schedule.days == "daily"
    assert loaded.analysis.max_per_run == 20
    assert loaded.analysis.enabled is True


def test_missing_config_gives_actionable_message(tmp_path):
    with pytest.raises(ConfigError) as excinfo:
        load_settings(tmp_path / "config.toml", tmp_path / ".env")
    message = str(excinfo.value)
    assert "config.example.toml" in message
    assert "setup.bat" in message or "setup.sh" in message


def test_invalid_timezone_is_reported(write_config):
    with pytest.raises(ConfigError) as excinfo:
        write_config(timezone="Mars/Olympus")
    assert "timezone" in str(excinfo.value)


def test_invalid_feed_url_is_reported(write_config):
    bad = '[[feeds]]\nname = "Bad"\nurl = "ftp://example.org/feed"\n'
    with pytest.raises(ConfigError) as excinfo:
        write_config(feeds=bad)
    assert "http" in str(excinfo.value)


def test_invalid_schedule_time_is_reported(write_config):
    with pytest.raises(ConfigError) as excinfo:
        write_config(schedule_time="25:99")
    assert "schedule.time" in str(excinfo.value)


def test_unknown_option_becomes_warning(write_config):
    config_path, _ = write_config()
    text = config_path.read_text(encoding="utf-8")
    text = text.replace("[general]", "[general]\nmax_per-run = 4", 1)
    config_path.write_text(text, encoding="utf-8")

    loaded = load_settings(config_path, config_path.parent / ".env")
    assert any("max_per-run" in warning for warning in loaded.warnings)


def test_relative_paths_resolve_against_project_root(tmp_path, monkeypatch):
    config = tmp_path / "config.toml"
    config.write_text(
        """
[general]
timezone = "UTC"
output_dir = "reports"
database = "data.db"
log_file = "run.log"

[keywords]
terms = ["influenza"]

[[feeds]]
name = "F"
url = "https://example.org/f.rss"
""",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)  # simulate launching from another folder
    loaded = load_settings(config, tmp_path / ".env")

    assert loaded.output_path == Path(settings_module.PROJECT_ROOT) / "reports"
    assert loaded.db_path == Path(settings_module.PROJECT_ROOT) / "data.db"
    assert loaded.log_path == Path(settings_module.PROJECT_ROOT) / "run.log"


def test_absolute_paths_are_kept(tmp_path, write_config):
    _, loaded = write_config()
    assert loaded.output_path == tmp_path / "output"
    assert loaded.db_path == tmp_path / "journalbrief.db"


def test_implicit_paths_reuse_existing_scifeedds_history(tmp_path, write_config, monkeypatch):
    config, _ = write_config()
    config.write_text(
        "\n".join(line for line in config.read_text().splitlines()
                  if not line.startswith(("database = ", "log_file = "))),
        encoding="utf-8",
    )
    monkeypatch.setattr(settings_module, "PROJECT_ROOT", tmp_path)
    old_database = tmp_path / "scifeedds.db"
    old_log = tmp_path / "scifeedds.log"
    old_database.touch()
    old_log.touch()

    loaded = load_settings(config, tmp_path / ".env")

    assert loaded.db_path == old_database
    assert loaded.log_path == old_log


def test_api_mode_detection(write_config, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://api.hku.hk/foundry/models/chat/completions")
    _, loaded = write_config()
    assert loaded.api_mode == "openai"

    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    settings_module.reset_settings_cache()
    _, loaded = write_config()
    assert loaded.api_mode == "anthropic"


def test_empty_keyword_list_is_rejected(write_config):
    with pytest.raises(ConfigError) as excinfo:
        write_config(keywords="[]")
    assert "keywords.terms" in str(excinfo.value)


def test_cookie_ttl_must_be_positive(write_config):
    with pytest.raises(ConfigError) as excinfo:
        write_config(ttl="0")
    assert "cookie_ttl_hours" in str(excinfo.value)

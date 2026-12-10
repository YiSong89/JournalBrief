"""Shared pytest fixtures for the JournalBrief test suite."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import settings as settings_module  # noqa: E402

MINIMAL_CONFIG = """\
[general]
timezone = "{timezone}"
output_dir = "{output}"
database = "{database}"
log_file = "{log}"
log_level = "INFO"

[keywords]
terms = {keywords}

[network]
request_timeout = 5
delay_between_feeds = 0

[analysis]
enabled = {analysis_enabled}
model = "test-model"
max_per_run = 3
delay_seconds = 0

[proxy]
enabled = false
browser = "chrome"
cookie_file = "{cookie}"
cookie_ttl_hours = {ttl}

[schedule]
time = "{schedule_time}"
days = "{days}"

{feeds}
"""

DEFAULT_FEEDS = """\
[[feeds]]
name = "Feed A"
url = "https://example.org/a.rss"

[[feeds]]
name = "Feed B"
url = "https://example.org/b.rss"
"""


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    settings_module.reset_settings_cache()
    yield
    settings_module.reset_settings_cache()


@pytest.fixture
def write_config(tmp_path):
    """Create a temporary config.toml and return (config_path, settings)."""

    def _write(**overrides):
        values = {
            "timezone": "UTC",
            "output": str(tmp_path / "output"),
            "database": str(tmp_path / "journalbrief.db"),
            "log": str(tmp_path / "journalbrief.log"),
            "keywords": '["influenza", "phylogenetics"]',
            "analysis_enabled": "true",
            "cookie": str(tmp_path / ".cookies.pkl"),
            "ttl": "24",
            "schedule_time": "09:30",
            "days": "weekdays",
            "feeds": DEFAULT_FEEDS,
        }
        values.update(overrides)
        config_path = tmp_path / "config.toml"
        config_path.write_text(MINIMAL_CONFIG.format(**values), encoding="utf-8")
        env_path = tmp_path / ".env"
        env_path.write_text("ANTHROPIC_AUTH_TOKEN=test-key\n", encoding="utf-8")
        settings_module.reset_settings_cache()
        loaded = settings_module.get_settings(config_path, env_path)
        return config_path, loaded

    return _write

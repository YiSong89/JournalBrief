"""Orchestrator state: when analysis is enabled/disabled and why."""

import settings as settings_module
from journalbrief import JournalBrief, run_self_check


def test_missing_api_key_disables_analysis(write_config, tmp_path, monkeypatch):
    config_path, _ = write_config()
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    settings_module.reset_settings_cache()
    loaded = settings_module.load_settings(config_path, tmp_path / "missing.env")

    app = JournalBrief(settings=loaded)
    assert app.enable_analysis is False
    assert any("API key" in reason for reason in app.analysis_reasons)


def test_analysis_disabled_in_config(write_config):
    _, loaded = write_config(analysis_enabled="false")
    # Simulate a key being present so only the config flag can disable analysis.
    loaded.api_key = "test-key"

    app = JournalBrief(settings=loaded)
    assert app.enable_analysis is False
    assert any("[analysis].enabled" in reason for reason in app.analysis_reasons)


def test_analysis_disabled_by_flag(write_config):
    _, loaded = write_config()
    loaded.api_key = "test-key"

    app = JournalBrief(enable_analysis=False, settings=loaded)
    assert app.enable_analysis is False
    assert any("--no-analysis" in reason for reason in app.analysis_reasons)


def test_keywords_and_feeds_come_from_config(write_config):
    _, loaded = write_config(keywords='["dengue", "flavivirus"]')
    app = JournalBrief(settings=loaded)

    assert app.filter.matches("Dengue virus outbreak") == ["dengue"]
    assert [feed.name for feed in app.settings.feeds] == ["Feed A", "Feed B"]


def test_placeholder_key_is_rejected(write_config):
    _, loaded = write_config()
    loaded.api_key = "your-api-key-here"

    app = JournalBrief(settings=loaded)
    assert app.enable_analysis is False
    assert any("placeholder" in reason for reason in app.analysis_reasons)


def test_self_check_allows_initial_setup_without_api_key(write_config, capsys):
    _, loaded = write_config()
    loaded.api_key = "your-api-key-here"

    assert run_self_check(loaded) == 1
    assert "[FAIL] API key" in capsys.readouterr().out
    assert run_self_check(loaded, no_analysis=True) == 0
    assert "[WARN] API key" in capsys.readouterr().out


def test_real_key_enables_analysis(write_config):
    _, loaded = write_config()
    loaded.api_key = "sk-test-1234567890"

    app = JournalBrief(settings=loaded)
    assert app.enable_analysis is True
    assert app.summarizer is not None


def test_redo_bypasses_processed_cache(write_config, tmp_path):
    from journalbrief import Database, HTMLReporter
    from settings import Feed

    _, loaded = write_config()
    loaded.feeds = [Feed("J", "https://example.org/rss")]
    loaded.network.delay_between_feeds = 0

    app = JournalBrief(enable_analysis=False, settings=loaded)
    app.db = Database(tmp_path / "redo.db")
    app.fetcher.fetch = lambda url, name: ([{
        "title": "Influenza A evolution",
        "link": "https://example.org/paper",
        "published": "2026-12-04",
        "summary": "phylogenetics",
        "author": "",
    }], None)
    app.reporter.generate = lambda articles, stats, status, output_dir=None: HTMLReporter().generate(
        articles, stats, status, output_dir=str(tmp_path / "out"))

    assert app.run()["stats"]["articles_matched"] == 1

    # Second normal run: the article is already processed.
    assert app.run()["stats"]["articles_matched"] == 0

    # Redo ignores the processed cache.
    assert app.run(redo=True)["stats"]["articles_matched"] == 1


def test_login_skipped_without_terminal(write_config):
    _, loaded = write_config()
    loaded.api_key = "sk-test-1234567890"
    loaded.proxy.enabled = True

    app = JournalBrief(settings=loaded)

    class NotAuthenticated:
        def is_authenticated(self):
            return False

    app.paper_accessor = NotAuthenticated()

    assert app.ensure_authenticated() is False
    assert app.enable_analysis is True  # open-access papers can still be summarized
    assert any("no interactive terminal" in reason for reason in app.analysis_reasons)

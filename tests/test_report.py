"""Report rendering: status banner, per-article notes, content."""

from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup
from journalbrief import HTMLReporter
from settings import PROJECT_ROOT

BANNER = '<div class="alert alert-warning">'
NOTE = "AI summary unavailable"


def _article(**overrides):
    article = {
        "title": "Influenza A virus evolution",
        "link": "https://example.org/paper",
        "feed_name": "Test Journal",
        "matched_keywords": ["influenza", "phylogenetics"],
        "published": "2026-12-04",
        "summary": "An abstract about influenza.",
    }
    article.update(overrides)
    return article


def _stats(**overrides):
    stats = {
        "feeds_total": 22,
        "feeds_ok": 22,
        "feeds_failed": 0,
        "articles_total": 440,
        "articles_matched": 1,
        "analysis_expected": True,
        "analyses_done": 0,
        "analysis_status": "all analyses failed: HTTP 400 Insufficient token.",
    }
    stats.update(overrides)
    return stats


def _render(tmp_path, articles, stats):
    path = HTMLReporter().generate(
        articles, stats, [{"name": "Test Journal", "ok": True, "articles": len(articles)}],
        output_dir=str(tmp_path / "out"))
    return Path(path).read_text(encoding="utf-8")


def test_report_embeds_branding_and_credits_author(write_config, tmp_path):
    write_config()
    report = BeautifulSoup(_render(tmp_path, [], _stats(articles_matched=0)), "html.parser")

    logo = report.select_one(".header-wordmark")
    favicon = report.select_one('link[rel="icon"]')
    assert logo["alt"] == "JournalBrief"
    for uri, asset in (
        (logo["src"], "journalbrief-logo-dark.svg"),
        (favicon["href"], "journalbrief-icon.svg"),
    ):
        assert uri.startswith("data:image/svg+xml,")
        assert unquote(uri.split(",", 1)[1]) == (PROJECT_ROOT / "assets" / asset).read_text(
            encoding="utf-8"
        )
    assert report.select_one('meta[name="author"]')["content"] == "Zoe SONG, The University of Hong Kong"
    assert "JournalBrief by Zoe SONG, The University of Hong Kong" in report.select_one(".footer").get_text()


def test_failed_analysis_shows_banner_and_note(write_config, tmp_path):
    write_config()
    article = _article(analysis_error="HTTP 400 from endpoint: Insufficient token.")
    html = _render(tmp_path, [article], _stats())

    assert "JournalBrief Summary" in html
    assert BANNER in html
    assert "were NOT generated" in html
    assert NOTE in html
    assert "Insufficient token" in html


def test_disabled_analysis_shows_banner(write_config, tmp_path):
    write_config(analysis_enabled="false")
    html = _render(tmp_path, [_article()], _stats(
        analysis_expected=False,
        analysis_status="analysis disabled: analysis disabled for this run (--no-analysis)",
    ))

    assert BANNER in html
    assert "AI summaries are disabled" in html


def test_no_banner_when_everything_summarized(write_config, tmp_path):
    write_config()
    analysis = {
        "summary": "A summary.",
        "key_findings": ["finding"],
        "limitations": ["limitation"],
        "possible_improvements": ["improvement"],
        "methodology_quality": "strong",
        "evidence_level": "high",
        "confidence_score": 0.9,
        "figures": [],
    }
    html = _render(tmp_path, [_article(analysis=analysis)], _stats(
        analyses_done=1, analysis_status="ok: 1/1 summarized"))

    assert BANNER not in html
    assert "A summary." in html
    assert "Key Findings" in html


def test_no_banner_without_matches(write_config, tmp_path):
    write_config()
    html = _render(tmp_path, [], _stats(articles_matched=0, analyses_done=0,
                                        analysis_status="no matched articles to summarize"))

    assert BANNER not in html
    assert "No matching articles found" in html


def test_partial_analysis_banner(write_config, tmp_path):
    write_config()
    articles = [_article(), _article(title="Second paper", link="https://example.org/2")]
    html = _render(tmp_path, articles, _stats(
        articles_matched=2, analyses_done=1,
        analysis_status="partial: 1/2 summarized; per-run limit reached"))

    assert BANNER in html
    assert "Only 1 of 2" in html


def test_report_contains_keywords_feed_and_figure(write_config, tmp_path):
    write_config()
    analysis = {
        "summary": "Summary.",
        "key_findings": ["k"],
        "limitations": ["l"],
        "possible_improvements": ["i"],
        "methodology_quality": "moderate",
        "evidence_level": "low",
        "confidence_score": 0.4,
        "figures": [{"url": "https://example.org/fig1.png", "caption": "Figure 1", "figure_num": "1"}],
    }
    html = _render(tmp_path, [_article(analysis=analysis)], _stats(
        analyses_done=1, analysis_status="ok: 1/1 summarized"))

    assert "Test Journal" in html
    assert ">influenza<" in html
    assert "https://example.org/fig1.png" in html
    assert "2026-12-04" in html

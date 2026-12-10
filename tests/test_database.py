"""Database schema migration and run logging."""

import sqlite3

from journalbrief import Database


def _legacy_db(path):
    """Create a database with the pre-2.0 run_log schema."""
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE processed (
        id TEXT PRIMARY KEY, title TEXT, link TEXT, feed_name TEXT,
        published TEXT, processed_at TEXT)""")
    conn.execute("""CREATE TABLE run_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT, feeds_total INTEGER,
        feeds_ok INTEGER, feeds_failed INTEGER, articles_total INTEGER,
        articles_matched INTEGER)""")
    conn.execute("""INSERT INTO run_log
        (run_at, feeds_total, feeds_ok, feeds_failed, articles_total, articles_matched)
        VALUES ('2026-03-30T14:06:04', 22, 22, 0, 442, 3)""")
    conn.commit()
    conn.close()


def test_legacy_schema_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    _legacy_db(path)

    database = Database(path)
    columns = {row[1] for row in
               sqlite3.connect(path).execute("PRAGMA table_info(run_log)")}

    assert {"analysis_expected", "analyses_done", "analysis_status"} <= columns

    recent = database.get_recent_runs(5)
    assert recent[0]["articles_matched"] == 3
    assert recent[0]["analysis_status"] == ""
    assert recent[0]["analyses_done"] == 0


def test_log_run_round_trip(tmp_path):
    database = Database(tmp_path / "new.db")
    database.log_run(
        feeds_total=2, feeds_ok=2, feeds_failed=0,
        articles_total=10, articles_matched=2,
        analysis_expected=True, analyses_done=1,
        analysis_status="partial: 1/2 summarized",
    )

    run = database.get_recent_runs(1)[0]
    assert run["analyses_done"] == 1
    assert run["analysis_expected"] is True
    assert run["analysis_status"].startswith("partial")


def test_processed_articles_are_deduplicated(tmp_path):
    database = Database(tmp_path / "dedupe.db")
    article_id = Database.generate_id("https://feed", "https://paper", "Title")

    assert not database.is_processed(article_id)
    database.mark_processed(article_id, "Title", "https://paper", "Feed", "2026-12-04")
    database.mark_processed(article_id, "Title", "https://paper", "Feed", "2026-12-04")

    assert database.is_processed(article_id)
    count = sqlite3.connect(tmp_path / "dedupe.db").execute(
        "SELECT COUNT(*) FROM processed").fetchone()[0]
    assert count == 1


def test_analysis_cache_round_trip(tmp_path):
    database = Database(tmp_path / "analysis.db")
    analysis = {
        "summary": "Summary",
        "key_findings": ["a"],
        "limitations": ["b"],
        "possible_improvements": ["c"],
        "methodology_quality": "strong",
        "evidence_level": "high",
        "confidence_score": 0.9,
    }
    database.save_analysis("id1", "Title", analysis, figures=[{"url": "x"}])

    assert database.has_analysis("id1")
    restored = database.get_analysis("id1")
    assert restored["key_findings"] == ["a"]
    assert restored["figures"] == [{"url": "x"}]

#!/usr/bin/env python3
"""
JournalBrief - Scientific RSS Feed Filter

Filters scientific journal RSS feeds by keywords and generates HTML summaries.
Designed for reliable daily manual runs.
"""

import sqlite3
import hashlib
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import List, Dict, Optional
from urllib.parse import quote

# Load .env before anything reads credentials, so a missing dotenv install
# cannot masquerade as "no API key found".
try:
    from dotenv import load_dotenv, find_dotenv
    load_dotenv(find_dotenv(usecwd=True))
except ImportError:
    pass

# Try imports early to fail fast
try:
    import feedparser
except ImportError:
    print("Error: feedparser not installed. Run: pip install feedparser")
    exit(1)

from settings import (APP_AUTHOR, APP_NAME, PROJECT_ROOT, VERSION, ConfigError, Settings,
                      configure_console, configure_logging, get_settings)

logger = logging.getLogger(__name__)


def _tz():
    """Current configured time zone."""
    return get_settings().tz


def _now_iso() -> str:
    return datetime.now(_tz()).isoformat()

# Try imports for analysis features
PAPER_ACCESS_ERROR = None
try:
    from paper_access import HKULProxyAccessor
    HAS_PAPER_ACCESS = True
except ImportError as e:
    HAS_PAPER_ACCESS = False
    PAPER_ACCESS_ERROR = str(e)

SUMMARIZER_ERROR = None
try:
    from summarizer import get_summarizer, HAS_CLAUDE
except ImportError as e:
    HAS_CLAUDE = False
    SUMMARIZER_ERROR = str(e)


class Database:
    """Simple SQLite database for tracking processed articles."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or get_settings().db_path)
        self._init_db()

    def _init_db(self):
        """Initialize database tables."""
        # Ensure directory exists
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS processed
                    (id TEXT PRIMARY KEY,
                     title TEXT,
                     link TEXT,
                     feed_name TEXT,
                     published TEXT,
                     processed_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS run_log
                    (id INTEGER PRIMARY KEY AUTOINCREMENT,
                     run_at TEXT,
                     feeds_total INTEGER,
                     feeds_ok INTEGER,
                     feeds_failed INTEGER,
                     articles_total INTEGER,
                     articles_matched INTEGER)''')
        c.execute('''CREATE TABLE IF NOT EXISTS paper_analysis
                    (article_id TEXT PRIMARY KEY,
                     title TEXT,
                     summary TEXT,
                     key_findings TEXT,
                     limitations TEXT,
                     possible_improvements TEXT,
                     methodology_quality TEXT,
                     evidence_level TEXT,
                     confidence_score REAL,
                     figures TEXT,
                     analyzed_at TEXT,
                     FOREIGN KEY (article_id) REFERENCES processed(id))''')

        # Migrate older run_log tables that predate analysis status tracking
        c.execute("PRAGMA table_info(run_log)")
        existing = {row[1] for row in c.fetchall()}
        for column, ddl in (
            ("analysis_expected", "INTEGER DEFAULT 0"),
            ("analyses_done", "INTEGER DEFAULT 0"),
            ("analysis_status", "TEXT DEFAULT ''"),
        ):
            if column not in existing:
                c.execute(f"ALTER TABLE run_log ADD COLUMN {column} {ddl}")

        conn.commit()
        conn.close()

    def is_processed(self, article_id: str) -> bool:
        """Check if article was already processed."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("SELECT 1 FROM processed WHERE id = ?", (article_id,))
        result = c.fetchone() is not None
        conn.close()
        return result

    def mark_processed(self, article_id: str, title: str, link: str,
                       feed_name: str, published: str):
        """Mark article as processed."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''INSERT OR IGNORE INTO processed
                    (id, title, link, feed_name, published, processed_at)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                  (article_id, title, link, feed_name, published,
                   _now_iso()))
        conn.commit()
        conn.close()

    def log_run(self, feeds_total: int, feeds_ok: int, feeds_failed: int,
                articles_total: int, articles_matched: int,
                analysis_expected: bool = False, analyses_done: int = 0,
                analysis_status: str = ""):
        """Log a processing run."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''INSERT INTO run_log
                    (run_at, feeds_total, feeds_ok, feeds_failed, articles_total,
                     articles_matched, analysis_expected, analyses_done, analysis_status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                  (_now_iso(), feeds_total, feeds_ok, feeds_failed,
                   articles_total, articles_matched, int(analysis_expected),
                   analyses_done, analysis_status))
        conn.commit()
        conn.close()

    def get_recent_runs(self, limit: int = 10) -> List[Dict]:
        """Get recent run statistics."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''SELECT run_at, feeds_total, feeds_ok, feeds_failed, articles_total,
                            articles_matched, analysis_expected, analyses_done, analysis_status
                    FROM run_log ORDER BY id DESC LIMIT ?''', (limit,))
        rows = c.fetchall()
        conn.close()
        return [
            {
                'run_at': row[0],
                'feeds_total': row[1],
                'feeds_ok': row[2],
                'feeds_failed': row[3],
                'articles_total': row[4],
                'articles_matched': row[5],
                'analysis_expected': bool(row[6]),
                'analyses_done': row[7] or 0,
                'analysis_status': row[8] or ''
            }
            for row in rows
        ]

    def save_analysis(self, article_id: str, title: str, analysis: Dict, figures: List[Dict] = None):
        """Save paper analysis to database."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''INSERT OR REPLACE INTO paper_analysis
                     (article_id, title, summary, key_findings, limitations,
                      possible_improvements, methodology_quality, evidence_level,
                      confidence_score, figures, analyzed_at)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                  (article_id,
                   title,
                   analysis.get('summary', ''),
                   json.dumps(analysis.get('key_findings', [])),
                   json.dumps(analysis.get('limitations', [])),
                   json.dumps(analysis.get('possible_improvements', [])),
                   analysis.get('methodology_quality', 'moderate'),
                   analysis.get('evidence_level', 'moderate'),
                   analysis.get('confidence_score', 0.5),
                   json.dumps(figures or []),
                   _now_iso()))

        conn.commit()
        conn.close()

    def get_analysis(self, article_id: str) -> Optional[Dict]:
        """Get analysis for an article."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute('''SELECT summary, key_findings, limitations, possible_improvements,
                        methodology_quality, evidence_level, confidence_score, figures
                 FROM paper_analysis WHERE article_id = ?''', (article_id,))
        row = c.fetchone()
        conn.close()

        if row:
            return {
                'summary': row[0],
                'key_findings': json.loads(row[1]) if row[1] else [],
                'limitations': json.loads(row[2]) if row[2] else [],
                'possible_improvements': json.loads(row[3]) if row[3] else [],
                'methodology_quality': row[4],
                'evidence_level': row[5],
                'confidence_score': row[6],
                'figures': json.loads(row[7]) if row[7] else []
            }
        return None

    def has_analysis(self, article_id: str) -> bool:
        """Check if article already has analysis."""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()
        c.execute("SELECT 1 FROM paper_analysis WHERE article_id = ?", (article_id,))
        result = c.fetchone() is not None
        conn.close()
        return result

    @staticmethod
    def generate_id(feed_url: str, link: str, title: str) -> str:
        """Generate unique article ID."""
        return hashlib.md5(f"{feed_url}|{link}|{title}".encode()).hexdigest()


class KeywordFilter:
    """Filter articles by keywords."""

    def __init__(self, keywords: List[str]):
        # Sort by length (longest first) for multi-word matches
        self.keywords = sorted([k.lower() for k in keywords], key=len, reverse=True)

    def matches(self, text: str) -> List[str]:
        """Return list of matching keywords (case-insensitive)."""
        if not text:
            return []
        text_lower = text.lower()
        return [kw for kw in self.keywords if kw in text_lower]

    def filter_article(self, article: Dict) -> Optional[List[str]]:
        """Return matched keywords if article matches, None otherwise."""
        # Combine title and summary for matching
        combined = f"{article.get('title', '')} {article.get('summary', '')}"
        matched = self.matches(combined)
        return matched if matched else None


class FeedFetcher:
    """Fetch and parse RSS feeds."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()

    @staticmethod
    def _pubmed_details(entry, pmid: str, summary: str) -> tuple:
        """Use a stable article URL and the full abstract when PubMed includes it."""
        from bs4 import BeautifulSoup

        doi = entry.get("dc_identifier", "").removeprefix("doi:")
        if doi.startswith("10."):
            link = "https://doi.org/" + quote(doi, safe="/")
        else:
            link = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

        for content in entry.get("content", []):
            soup = BeautifulSoup(content.get("value", ""), "html.parser")
            heading = soup.find("p", string="ABSTRACT")
            abstract = heading.find_next_sibling("p") if heading else None
            if abstract:
                summary = escape(" ".join(abstract.get_text().split()))
                break
        return link, summary

    def fetch(self, feed_url: str, feed_name: str) -> tuple:
        """Fetch feed, return (articles, error_message).

        Returns empty list on error, never raises.
        """
        try:
            try:
                import requests
                response = requests.get(
                    feed_url,
                    timeout=self.settings.network.request_timeout,
                    headers={"User-Agent": self.settings.network.user_agent},
                )
                response.raise_for_status()
                feed = feedparser.parse(response.content)
            except ImportError:
                feed = feedparser.parse(feed_url)
                if feed.get("status", 200) >= 400:
                    raise ValueError(f"HTTP {feed.status} for {feed_url}")

            if not feed.version:
                raise ValueError(f"Response from {feed_url} is not an RSS or Atom feed")

            parse_error = feed.get("bozo_exception")
            if parse_error:
                if not feed.entries:
                    raise ValueError(f"Could not parse feed from {feed_url}: {parse_error}")
                logger.warning("Feed parsing issue for %s: %s", feed_url, parse_error)

            if not feed.entries:
                logger.warning("No entries found for feed: %s", feed_url)

            articles = []
            for entry in feed.entries:
                link = entry.get('link', '')
                summary = entry.get('summary', entry.get('description', ''))
                entry_id = entry.get('id', '')
                pmid = entry_id.removeprefix("pubmed:")
                if pmid != entry_id and pmid.isdigit():
                    link, summary = self._pubmed_details(entry, pmid, summary)

                articles.append({
                    'title': entry.get('title', 'No title'),
                    'link': link,
                    'published': entry.get('published', entry.get('updated', '')),
                    'summary': summary,
                    'author': entry.get('author', ''),
                })

            return articles, None

        except Exception as e:
            error = f"{type(e).__name__}: {str(e)}"
            return [], error


class HTMLReporter:
    """Generate HTML summary report."""

    @staticmethod
    def _svg_data_uri(filename: str) -> str:
        path = PROJECT_ROOT / "assets" / filename
        if not path.is_file():
            return ""
        return "data:image/svg+xml," + quote(path.read_text(encoding="utf-8"), safe="")

    def generate(self, articles: List[Dict], run_stats: Dict,
                 feed_status: List[Dict], output_dir: Optional[str] = None) -> str:
        """Generate HTML report, return file path."""
        settings = get_settings()
        output_dir = Path(output_dir) if output_dir else settings.output_path
        os.makedirs(output_dir, exist_ok=True)

        date_str = datetime.now(settings.tz).strftime('%Y-%m-%d')
        filename = f"summary_{date_str}.html"
        filepath = os.path.join(output_dir, filename)

        # Group by feed
        by_feed = {}
        for article in articles:
            feed = article.get('feed_name', 'Unknown')
            if feed not in by_feed:
                by_feed[feed] = []
            by_feed[feed].append(article)

        html = self._render_html(articles, by_feed, run_stats, feed_status)

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(html)

        return filepath

    def _render_html(self, articles: List[Dict], by_feed: Dict,
                     run_stats: Dict, feed_status: List[Dict]) -> str:
        """Render HTML with paper analysis."""

        # Build feed status section
        feed_status_html = ""
        for fs in feed_status:
            status_icon = "✓" if fs['ok'] else "✗"
            status_class = "ok" if fs['ok'] else "failed"
            feed_status_html += f'''
            <div class="feed-status {status_class}">
                <span class="icon">{status_icon}</span>
                <span class="name">{fs['name']}</span>
                <span class="count">{fs['articles']} articles</span>
            </div>'''

        # Build analysis status banner (never fail silently)
        analysis_status = run_stats.get('analysis_status', '') or ''
        analysis_expected = run_stats.get('analysis_expected', False)
        analyses_done = run_stats.get('analyses_done', 0)
        matched_count = run_stats.get('articles_matched', 0)
        analysis_banner = ""

        if matched_count == 0:
            analysis_banner = ""
        elif analysis_expected and analyses_done == 0:
            analysis_banner = f'''
    <div class="alert alert-warning">
        <strong>AI summaries were NOT generated for this run.</strong>
        <p>{analysis_status or 'Unknown error.'}</p>
        <p>The articles below are filtered results only. Check the API credentials/quota and the HKU full-text login, then re-run.</p>
    </div>'''
        elif not analysis_expected:
            analysis_banner = f'''
    <div class="alert alert-warning">
        <strong>AI summaries are disabled.</strong>
        <p>{analysis_status or 'Analysis was turned off for this run.'}</p>
    </div>'''
        elif analyses_done < matched_count:
            analysis_banner = f'''
    <div class="alert alert-warning">
        <strong>Only {analyses_done} of {matched_count} matched articles were summarized.</strong>
        <p>{analysis_status}</p>
    </div>'''

        # Build articles section with analysis
        articles_html = ""
        for feed_name, feed_articles in by_feed.items():
            articles_html += f'''
    <div class="feed-section">
        <h2 class="feed-title">{feed_name} ({len(feed_articles)} articles)</h2>'''

            for article in feed_articles:
                keywords_html = "".join(
                    f'<span class="keyword">{kw}</span>'
                    for kw in article.get('matched_keywords', [])
                )

                pub_date = article.get('published', '')[:10] if article.get('published') else ''

                # Analysis section
                analysis = article.get('analysis')
                analysis_html = ""

                if analysis:
                    # Quality badges
                    quality_colors = {
                        'strong': '#27ae60',
                        'moderate': '#f39c12',
                        'weak': '#e74c3c'
                    }
                    evidence_colors = {
                        'high': '#27ae60',
                        'moderate': '#f39c12',
                        'low': '#e67e22',
                        'very low': '#e74c3c'
                    }

                    quality_color = quality_colors.get(analysis.get('methodology_quality', 'moderate'), '#999')
                    evidence_color = evidence_colors.get(analysis.get('evidence_level', 'moderate'), '#999')
                    confidence = analysis.get('confidence_score', 0.5)

                    # Key findings
                    findings_html = ""
                    for finding in analysis.get('key_findings', []):
                        findings_html += f'<li>{finding}</li>'

                    # Limitations
                    limitations_html = ""
                    for lim in analysis.get('limitations', []):
                        limitations_html += f'<li class="limitation">{lim}</li>'

                    # Improvements
                    improvements_html = ""
                    for imp in analysis.get('possible_improvements', []):
                        improvements_html += f'<li class="improvement">{imp}</li>'

                    # Figures
                    figures_html = ""
                    for fig in analysis.get('figures', [])[:2]:  # Max 2 figures
                        if fig.get('url'):
                            figures_html += f'''
                            <div class="figure">
                                <img src="{fig['url']}" alt="Figure {fig.get('figure_num', '')}" loading="lazy">
                                <p class="figure-caption">{fig.get('caption', '')[:200]}</p>
                            </div>'''

                    analysis_html = f'''
        <div class="analysis">
            <div class="analysis-header">
                <span class="quality-badge" style="background: {quality_color}">
                    Methodology: {analysis.get('methodology_quality', 'N/A')}
                </span>
                <span class="quality-badge" style="background: {evidence_color}">
                    Evidence: {analysis.get('evidence_level', 'N/A')}
                </span>
                <span class="quality-badge confidence">
                    Confidence: {confidence:.0%}
                </span>
            </div>

            <div class="analysis-section">
                <h4>Summary</h4>
                <p class="summary-text">{analysis.get('summary', 'No summary available')}</p>
            </div>

            <div class="analysis-section">
                <h4>Key Findings</h4>
                <ul class="findings">{findings_html}</ul>
            </div>

            <div class="analysis-section">
                <h4>Limitations</h4>
                <ul class="limitations">{limitations_html}</ul>
            </div>

            <div class="analysis-section">
                <h4>Possible Improvements</h4>
                <ul class="improvements">{improvements_html}</ul>
            </div>

            {figures_html if figures_html else ''}
        </div>'''
                elif article.get('analysis_error'):
                    analysis_html = f'''
        <div class="analysis-missing">
            <strong>AI summary unavailable:</strong> {article['analysis_error']}
        </div>'''

                # Truncate original summary
                orig_summary = article.get('summary', '')
                if len(orig_summary) > 300:
                    orig_summary = orig_summary[:300] + "..."

                articles_html += f'''
        <div class="article">
            <h3 class="article-title">
                <a href="{article.get('link', '#')}" target="_blank">{article.get('title', 'No title')}</a>
            </h3>
            <div class="article-meta">
                <span class="date">{pub_date}</span>
                <div class="keywords">{keywords_html}</div>
            </div>
            <div class="original-summary">{orig_summary}</div>
            {analysis_html}
        </div>'''

            articles_html += '''
    </div>'''

        icon_data_uri = self._svg_data_uri("journalbrief-icon.svg")
        wordmark_data_uri = self._svg_data_uri("journalbrief-logo-dark.svg")
        favicon_html = (
            f'\n    <link rel="icon" type="image/svg+xml" href="{icon_data_uri}">'
            if icon_data_uri else ""
        )
        header_logo_html = ""
        heading = f"{APP_NAME} Summary with Critical Analysis"
        if wordmark_data_uri:
            header_logo_html = (
                f'<img src="{wordmark_data_uri}" alt="{APP_NAME}" '
                'width="320" height="73" class="header-wordmark">'
            )
            heading = "Summary with Critical Analysis"
        elif icon_data_uri:
            header_logo_html = (
                f'<img src="{icon_data_uri}" alt="" width="44" height="44" class="header-logo">'
            )

        # Full HTML with enhanced styles
        return f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="author" content="{APP_AUTHOR}">
    <title>{APP_NAME} Summary - {datetime.now(_tz()).strftime('%Y-%m-%d')}</title>{favicon_html}
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            max-width: 1000px;
            margin: 0 auto;
            padding: 20px;
            background: #f5f5f5;
            line-height: 1.6;
        }}
        .header {{
            background: linear-gradient(135deg, #2c3e50, #3498db);
            color: white;
            padding: 25px;
            border-radius: 8px;
            margin-bottom: 20px;
        }}
        .header-brand {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 14px;
            margin-bottom: 12px;
        }}
        .header-wordmark {{
            display: block;
            max-width: 100%;
            height: auto;
        }}
        .header-logo {{
            width: 44px;
            height: 44px;
            border-radius: 10px;
            flex-shrink: 0;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.22);
        }}
        .header h1 {{ margin: 0; }}
        .stats {{
            display: flex;
            gap: 15px;
            flex-wrap: wrap;
        }}
        .stat {{
            background: rgba(255,255,255,0.2);
            padding: 10px 15px;
            border-radius: 5px;
        }}
        .stat-value {{ font-size: 1.5em; font-weight: bold; }}
        .stat-label {{ font-size: 0.85em; opacity: 0.9; }}
        .status-panel {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }}
        .status-panel h2 {{ margin: 0 0 15px 0; color: #333; }}
        .feed-status {{
            display: flex;
            align-items: center;
            padding: 8px 0;
            border-bottom: 1px solid #eee;
        }}
        .feed-status.ok .icon {{ color: #27ae60; }}
        .feed-status.failed .icon {{ color: #e74c3c; }}
        .feed-status .icon {{ font-size: 1.2em; margin-right: 10px; width: 20px; }}
        .feed-status .name {{ flex: 1; }}
        .feed-status .count {{ color: #666; font-size: 0.9em; }}
        .feed-section {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }}
        .feed-title {{
            color: #2c3e50;
            border-bottom: 2px solid #3498db;
            padding-bottom: 10px;
            margin: 0 0 15px 0;
        }}
        .article {{
            border: 1px solid #e0e0e0;
            padding: 20px;
            margin-bottom: 20px;
            border-radius: 5px;
            background: #fafafa;
        }}
        .article-title {{
            margin: 0 0 8px 0;
        }}
        .article-title a {{
            color: #2980b9;
            text-decoration: none;
        }}
        .article-title a:hover {{ text-decoration: underline; }}
        .article-meta {{
            font-size: 0.85em;
            color: #666;
            margin-bottom: 10px;
        }}
        .keywords {{ display: inline-flex; gap: 5px; margin-left: 10px; }}
        .keyword {{
            background: #e3f2fd;
            color: #1565c0;
            padding: 2px 8px;
            border-radius: 10px;
            font-size: 0.9em;
        }}
        .original-summary {{
            color: #666;
            font-size: 0.9em;
            font-style: italic;
            margin-bottom: 15px;
            padding: 10px;
            background: #f0f0f0;
            border-radius: 4px;
        }}

        /* Analysis styles */
        .analysis {{
            margin-top: 15px;
            padding-top: 15px;
            border-top: 2px solid #3498db;
        }}
        .analysis-header {{
            display: flex;
            gap: 10px;
            flex-wrap: wrap;
            margin-bottom: 15px;
        }}
        .quality-badge {{
            padding: 4px 12px;
            border-radius: 15px;
            color: white;
            font-size: 0.8em;
            font-weight: 500;
        }}
        .quality-badge.confidence {{
            background: #9b59b6;
        }}
        .analysis-section {{
            margin-bottom: 15px;
        }}
        .analysis-section h4 {{
            margin: 0 0 8px 0;
            color: #2c3e50;
            font-size: 0.95em;
        }}
        .summary-text {{
            color: #333;
            background: #e8f4f8;
            padding: 10px;
            border-radius: 4px;
            border-left: 3px solid #3498db;
        }}
        .findings, .limitations, .improvements {{
            margin: 0;
            padding-left: 20px;
        }}
        .findings li {{
            color: #333;
            margin-bottom: 5px;
        }}
        .limitations li {{
            color: #c0392b;
            margin-bottom: 5px;
        }}
        .improvements li {{
            color: #27ae60;
            margin-bottom: 5px;
        }}
        .figure {{
            margin-top: 15px;
            padding: 10px;
            background: white;
            border: 1px solid #ddd;
            border-radius: 4px;
        }}
        .figure img {{
            max-width: 100%;
            height: auto;
            border-radius: 4px;
        }}
        .figure-caption {{
            font-size: 0.85em;
            color: #666;
            margin: 8px 0 0 0;
        }}

        .no-articles {{
            text-align: center;
            padding: 40px;
            color: #666;
        }}
        .alert {{
            padding: 15px 20px;
            border-radius: 8px;
            margin-bottom: 20px;
            border-left: 5px solid #e74c3c;
            background: #fdecea;
            color: #611a15;
        }}
        .alert p {{ margin: 6px 0 0 0; }}
        .alert-warning {{ border-left-color: #e67e22; background: #fff4e5; color: #6b3d00; }}
        .analysis-missing {{
            margin-top: 15px;
            padding: 10px 15px;
            border-radius: 4px;
            background: #fff4e5;
            border-left: 3px solid #e67e22;
            color: #6b3d00;
            font-size: 0.9em;
        }}
        .footer {{
            text-align: center;
            padding: 20px;
            color: #666;
            font-size: 0.9em;
        }}
    </style>
</head>
<body>
    <div class="header">
        <div class="header-brand">
            {header_logo_html}
            <h1>{heading}</h1>
        </div>
        <div class="stats">
            <div class="stat">
                <div class="stat-value">{len(articles)}</div>
                <div class="stat-label">Matched Articles</div>
            </div>
            <div class="stat">
                <div class="stat-value">{run_stats['feeds_ok']}/{run_stats['feeds_total']}</div>
                <div class="stat-label">Feeds OK</div>
            </div>
            <div class="stat">
                <div class="stat-value">{run_stats['articles_total']}</div>
                <div class="stat-label">Total Scanned</div>
            </div>
        </div>
        <div style="margin-top: 10px; opacity: 0.9;">
            Generated: {datetime.now(_tz()).strftime('%Y-%m-%d %H:%M %Z')}
        </div>
    </div>

    <div class="status-panel">
        <h2>Feed Status</h2>
        {feed_status_html}
    </div>

    {analysis_banner}

    {articles_html if articles else '<div class="no-articles"><h2>No matching articles found</h2><p>No articles matched your keywords today.</p></div>'}

    <div class="footer">
        <p>{APP_NAME} by {APP_AUTHOR}</p>
        <p>Keywords: {', '.join(get_settings().keywords)}</p>
        <p>Analysis powered by AI with critical thinking framework</p>
    </div>
</body>
</html>'''



class JournalBrief:
    """Main orchestrator."""

    def __init__(self, enable_analysis: bool = True, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.db = Database(self.settings.db_path)
        self.filter = KeywordFilter(self.settings.keywords)
        self.fetcher = FeedFetcher(self.settings)
        self.reporter = HTMLReporter()

        # Analysis components (optional). Collect every reason so the report and
        # run_log explain *why* summaries are missing instead of failing silently.
        self.analysis_reasons: List[str] = []
        self._last_analysis_error: Optional[str] = None
        self.enable_analysis = False
        self._init_analysis(enable_analysis)

    def _init_analysis(self, enable_analysis: bool) -> None:
        settings = self.settings

        if not enable_analysis:
            self.analysis_reasons.append("analysis disabled for this run (--no-analysis)")
        if not settings.analysis.enabled:
            self.analysis_reasons.append(
                "analysis disabled in config.toml ([analysis].enabled = false)")
        if settings.api_key_is_placeholder():
            self.analysis_reasons.append(
                "API key in .env is still the template placeholder - replace it with your key")
        elif not settings.has_api_key():
            self.analysis_reasons.append(
                "no API key found (put ANTHROPIC_AUTH_TOKEN in .env next to this file)")
        if not HAS_PAPER_ACCESS:
            self.analysis_reasons.append(f"paper_access unavailable ({PAPER_ACCESS_ERROR})")
        if not HAS_CLAUDE:
            self.analysis_reasons.append(f"summarizer unavailable ({SUMMARIZER_ERROR})")

        self.enable_analysis = not self.analysis_reasons

        if not self.enable_analysis:
            print("  Paper analysis: DISABLED")
            for reason in self.analysis_reasons:
                print(f"    - {reason}")
            return

        try:
            self.paper_accessor = HKULProxyAccessor()
            self.summarizer = get_summarizer(model=settings.analysis.model)
            print(f"  Paper analysis: ENABLED ({settings.analysis.model} via "
                  f"{self.summarizer.mode} API)")
        except Exception as e:
            self.analysis_reasons.append(f"analysis init failed: {e}")
            self.enable_analysis = False
            print("  Paper analysis: DISABLED")
            for reason in self.analysis_reasons:
                print(f"    - {reason}")

    def ensure_authenticated(self) -> bool:
        """Make sure full text is reachable; prompt for a browser login if needed.

        Returns True when the run may proceed (proxy disabled counts as "proceed":
        open-access papers can still be summarized).
        """
        if not self.enable_analysis:
            return False

        if not self.settings.proxy.enabled:
            print("  Institutional proxy: disabled (open-access full text only)")
            return True

        if self.paper_accessor.is_authenticated():
            print(f"  Institutional proxy: using cached login "
                  f"(TTL {self.settings.proxy.cookie_ttl_hours}h)")
            return True

        if not sys.stdin or not getattr(sys.stdin, "isatty", lambda: False)():
            print("  Institutional proxy: no cached login and no terminal for the login prompt.")
            print("  Continuing with open-access full text only.")
            self.analysis_reasons.append(
                "institutional login required but no interactive terminal")
            return False

        print("\n" + "=" * 60)
        print("Institutional login required for paywalled full text")
        print("=" * 60)
        print(f"Expected proxy domain suffix: {self.settings.proxy.ezproxy_suffix}")
        print("A browser window will open; log in, open a full article, then come back.\n")

        try:
            success = self.paper_accessor.authenticate()
        except (EOFError, KeyboardInterrupt, OSError, RuntimeError):
            success = False
            print("\n[SKIPPED] No interactive terminal available for login.")

        if success:
            print("\n[SUCCESS] Login saved for the configured cookie lifetime.\n")
        else:
            print("\n[FAILED] Login was not completed.")
            print("  Only open-access papers will be summarized in this run.\n")
            self.analysis_reasons.append("institutional login not completed")

        return success

    def analyze_article(self, article: Dict, feed_url: str) -> Optional[Dict]:
        """Fetch and analyze a single article."""
        self._last_analysis_error = None

        if not self.enable_analysis:
            self._last_analysis_error = "; ".join(self.analysis_reasons) or "analysis disabled"
            return None

        article_id = Database.generate_id(
            feed_url,
            article['link'],
            article['title']
        )

        # Check if already analyzed
        if self.db.has_analysis(article_id):
            return self.db.get_analysis(article_id)

        use_proxy = self.settings.proxy.enabled

        try:
            # Fetch paper content through proxy
            content, error = self.paper_accessor.fetch_paper_content(
                article['link'], use_proxy=use_proxy)

            if not content:
                print(f"    Could not fetch content: {error}")
                self._last_analysis_error = f"could not fetch full text ({error})"
                return None

            # Analyze with AI
            analysis = self.summarizer.analyze_paper(
                title=article['title'],
                content=content
            )

            if analysis:
                # Get figures
                figures = []
                if self.settings.analysis.include_figures:
                    figures = self.paper_accessor.extract_figures(
                        article['link'], use_proxy=use_proxy)

                # Save to database
                self.db.save_analysis(
                    article_id,
                    article['title'],
                    analysis.to_dict(),
                    figures
                )

                result = analysis.to_dict()
                result['figures'] = figures
                return result

            self._last_analysis_error = (
                getattr(self.summarizer, 'last_error', None)
                or "AI returned no analysis"
            )
            print(f"    Analysis failed: {self._last_analysis_error}")

        except Exception as e:
            self._last_analysis_error = f"{type(e).__name__}: {e}"
            print(f"    Analysis failed: {e}")

        return None

    def run(self, max_analyses: Optional[int] = None, redo: bool = False) -> Dict:
        """Run the feed processing pipeline once.

        Args:
            max_analyses: override for [analysis].max_per_run.
            redo: ignore the processed-article cache and re-evaluate every article
                in the current feeds (used to regenerate today's report).
        """
        settings = self.settings
        if max_analyses is None:
            max_analyses = settings.analysis.max_per_run

        feeds = settings.feeds

        print(f"\n{APP_NAME} - Processing {len(feeds)} feeds...")
        print("=" * 60)

        analysis_requested = self.enable_analysis

        if analysis_requested:
            print("\nChecking full-text access...")
            self.ensure_authenticated()

        matched_articles = []
        feed_status = []
        total_articles = 0
        feeds_ok = 0
        feeds_failed = 0
        analyses_done = 0

        for i, feed in enumerate(feeds, 1):
            feed_name = feed.name
            feed_url = feed.url

            print(f"[{i}/{len(feeds)}] {feed_name}...", end=" ", flush=True)

            articles, error = self.fetcher.fetch(feed_url, feed_name)

            if error:
                feeds_failed += 1
                feed_status.append({'name': feed_name, 'ok': False, 'articles': 0, 'error': error})
                logger.error("Feed failed: %s (%s)", feed_name, error)
                print(f"FAILED ({error})")
                continue

            feeds_ok += 1
            feed_matched = 0

            for article in articles:
                total_articles += 1
                article_id = Database.generate_id(feed_url, article['link'], article['title'])

                # Skip already processed unless this is an explicit redo
                if not redo and self.db.is_processed(article_id):
                    continue

                # Check keywords
                matched_keywords = self.filter.filter_article(article)

                if matched_keywords:
                    article['feed_name'] = feed_name
                    article['matched_keywords'] = matched_keywords
                    article['feed_url'] = feed_url

                    # Analyze paper if enabled and within limit
                    if self.enable_analysis and analyses_done < max_analyses:
                        print(f"    Analyzing: {article['title'][:50]}...")
                        analysis = self.analyze_article(article, feed_url)
                        if analysis:
                            article['analysis'] = analysis
                            analyses_done += 1
                        else:
                            article['analysis_error'] = (
                                self._last_analysis_error or "AI analysis failed"
                            )
                        if settings.analysis.delay_seconds > 0:
                            time.sleep(settings.analysis.delay_seconds)
                    elif self.enable_analysis:
                        article['analysis_error'] = (
                            f"per-run limit of {max_analyses} analyses reached")
                    else:
                        article['analysis_error'] = (
                            "; ".join(self.analysis_reasons) or "analysis disabled")

                    matched_articles.append(article)
                    feed_matched += 1

                # Mark as processed (even non-matching to avoid re-checking)
                self.db.mark_processed(
                    article_id, article['title'], article['link'],
                    feed_name, article['published']
                )

            feed_status.append({'name': feed_name, 'ok': True, 'articles': feed_matched})
            print(f"OK ({len(articles)} articles, {feed_matched} matched)")

            # Be nice to servers
            if i < len(feeds):
                time.sleep(settings.network.delay_between_feeds)

        # Generate report
        analysis_errors: List[str] = []
        for article in matched_articles:
            err = article.get('analysis_error')
            if err and err not in analysis_errors:
                analysis_errors.append(err)

        if not analysis_requested:
            analysis_status = "analysis disabled: " + "; ".join(self.analysis_reasons)
        elif not matched_articles:
            analysis_status = "no matched articles to summarize"
        elif analyses_done == 0:
            analysis_status = "all analyses failed: " + "; ".join(analysis_errors[:3])
        elif analyses_done < len(matched_articles):
            analysis_status = (
                f"partial: {analyses_done}/{len(matched_articles)} summarized; "
                + "; ".join(analysis_errors[:2])
            )
        else:
            analysis_status = f"ok: {analyses_done}/{len(matched_articles)} summarized"

        run_stats = {
            'feeds_total': len(feeds),
            'feeds_ok': feeds_ok,
            'feeds_failed': feeds_failed,
            'articles_total': total_articles,
            'articles_matched': len(matched_articles),
            'analysis_expected': analysis_requested,
            'analyses_done': analyses_done,
            'analysis_status': analysis_status,
        }

        html_path = self.reporter.generate(matched_articles, run_stats, feed_status)

        # Log run
        self.db.log_run(**run_stats)
        logger.info("Run finished: %s feeds OK, %s matched, %s summarized",
                    feeds_ok, len(matched_articles), analyses_done)

        print("=" * 60)

        return {
            'html_path': html_path,
            'stats': run_stats,
            'feed_status': feed_status,
            'articles': matched_articles
        }


# Name used by earlier Python scripts.
SciFeedds = JournalBrief


def _next_run_at(now: datetime, time_str: str, days: str) -> datetime:
    """Next occurrence of HH:MM in the given day pattern (after ``now``)."""
    hour, minute = (int(part) for part in time_str.split(":"))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    while days == "weekdays" and candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def run_scheduled(settings: Settings, max_analyses: Optional[int]) -> int:
    """Run forever, once per configured day/time."""
    tz = settings.tz
    print(f"{APP_NAME} scheduler started: {settings.schedule.days} at "
          f"{settings.schedule.time} ({settings.general.timezone})")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            now = datetime.now(tz)
            next_run = _next_run_at(now, settings.schedule.time, settings.schedule.days)
            minutes = max(0, int((next_run - now).total_seconds() // 60))
            print(f"Next run: {next_run.strftime('%Y-%m-%d %H:%M %Z')} (in ~{minutes} min)")
            logger.info("Next scheduled run at %s", next_run.isoformat())

            while True:
                remaining = (next_run - datetime.now(tz)).total_seconds()
                if remaining <= 0:
                    break
                time.sleep(min(30.0, remaining))

            app = JournalBrief(settings=settings)
            try:
                app.run(max_analyses=max_analyses)
            except Exception as e:  # keep the scheduler alive
                logger.exception("Scheduled run failed: %s", e)
                print(f"Scheduled run failed: {e}")
    except KeyboardInterrupt:
        print("\nScheduler stopped.")
        return 0


def _writable(path: Path) -> Optional[str]:
    """Return an error message if the directory is not writable, else None."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".journalbrief_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return None
    except OSError as e:
        return str(e)


def _cookie_age_hours(path: Path) -> Optional[float]:
    if not path.exists():
        return None
    try:
        import pickle
        with open(path, "rb") as f:
            data = pickle.load(f)
        return (datetime.now() - datetime.fromisoformat(data["timestamp"])).total_seconds() / 3600.0
    except Exception:
        return None


def run_self_check(settings: Settings, *, no_analysis: bool = False) -> int:
    """Validate environment, config, credentials and paths in one screen."""
    import importlib
    import platform

    print(f"\n{APP_NAME} self-check")
    print("=" * 60)
    failures = 0
    warnings = 0

    def line(ok, label, detail, *, warn=False):
        nonlocal failures, warnings
        if ok:
            status = "OK  "
        elif warn:
            status = "WARN"
            warnings += 1
        else:
            status = "FAIL"
            failures += 1
        print(f"  [{status}] {label:<12} {detail}")

    py_ok = sys.version_info >= (3, 9)
    line(py_ok, "Python", f"{platform.python_version()} on {platform.system()} {platform.release()}")
    line(True, "Folder", str(PROJECT_ROOT))

    modules = {
        "feedparser": "feedparser",
        "requests": "requests",
        "bs4": "beautifulsoup4",
        "lxml": "lxml",
        "dotenv": "python-dotenv",
    }
    missing = []
    for module, package in modules.items():
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(package)
    line(not missing, "Dependencies",
         "all installed" if not missing else f"missing: {', '.join(missing)}")

    try:
        importlib.import_module("selenium")
        selenium_ok = True
    except ImportError:
        selenium_ok = False
    line(selenium_ok, "Selenium", "installed" if selenium_ok else "not installed (only needed for proxy login)",
         warn=not selenium_ok)

    line(True, "Config", f"{settings.config_path} ({len(settings.feeds)} feeds, "
                         f"{len(settings.keywords)} keywords)")
    for warning in settings.warnings:
        line(False, "Config", warning, warn=True)

    line(True, "Time zone", settings.general.timezone)
    line(True, "Schedule", f"{settings.schedule.days} at {settings.schedule.time}")

    analysis_enabled = settings.analysis.enabled and not no_analysis
    key = settings.api_key or ""
    if settings.api_key_is_placeholder():
        line(False, "API key", "still the template placeholder - edit .env to enable AI summaries",
             warn=not analysis_enabled)
    elif key:
        masked = key[:4] + "..." + key[-2:] if len(key) > 8 else "***"
        line(True, "API key", f"{masked} -> {settings.api_mode} endpoint "
                              f"({settings.api_base_url or 'api.anthropic.com'})")
    else:
        line(False, "API key", "missing in .env (AI summaries will be disabled)",
             warn=not analysis_enabled)

    if not analysis_enabled:
        line(True, "Analysis", "skipped for this check" if no_analysis else "disabled in config.toml")
    else:
        line(True, "Analysis", f"model {settings.analysis.model}, "
                               f"max {settings.analysis.max_per_run}/run")

    output_err = _writable(settings.output_path)
    line(output_err is None, "Output", str(settings.output_path) if not output_err else output_err)

    db_err = _writable(settings.db_path.parent)
    line(db_err is None, "Database", str(settings.db_path) if not db_err else db_err)

    log_err = _writable(settings.log_path.parent)
    line(log_err is None, "Log file", str(settings.log_path) if not log_err else log_err)

    if settings.proxy.enabled:
        age = _cookie_age_hours(settings.cookie_path)
        ttl = settings.proxy.cookie_ttl_hours
        if age is None:
            line(False, "Login cookie", f"{settings.cookie_path.name} not found "
                                        "(a browser login will be requested)", warn=True)
        elif age <= ttl:
            line(True, "Login cookie", f"{age:.1f}h old, TTL {ttl}h")
        else:
            line(False, "Login cookie", f"{age:.1f}h old, TTL {ttl}h -> expired",
                 warn=True)
    else:
        line(True, "Proxy", "disabled (open access only)")

    try:
        runs = Database(settings.db_path).get_recent_runs(1)
        line(True, "History", f"{len(runs)} recent run(s) recorded")
    except Exception as e:
        line(False, "History", str(e))

    print("=" * 60)
    if failures:
        print(f"  {failures} problem(s) need attention before running.")
    else:
        print("  Ready to run.")
        if warnings:
            print(f"  {warnings} warning(s) - see above.")
    print()
    return 1 if failures else 0


def main(argv=None) -> int:
    """CLI entry point."""
    import argparse

    configure_console()

    parser = argparse.ArgumentParser(
        prog=APP_NAME.lower(),
        description="Filter scientific journal RSS feeds and build an HTML digest.")
    parser.add_argument("--config", metavar="PATH", help="use an alternative config.toml")
    parser.add_argument("--check", action="store_true", help="validate setup and exit")
    parser.add_argument("--schedule", action="store_true",
                        help="run every day at [schedule].time until Ctrl+C")
    parser.add_argument("--list-feeds", action="store_true", help="list configured feeds")
    parser.add_argument("--stats", action="store_true", help="show recent run history")
    parser.add_argument("--no-analysis", action="store_true", help="skip AI analysis")
    parser.add_argument("--redo", action="store_true",
                        help="re-fetch feeds and regenerate today's report, "
                             "ignoring already-processed articles")
    parser.add_argument("--analyze-only", metavar="URL", help="analyze a single paper URL")
    parser.add_argument("--max-analyses", type=int, default=None,
                        help="max papers to analyze this run (default: config)")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    args = parser.parse_args(argv)

    try:
        settings = get_settings(Path(args.config) if args.config else None)
    except ConfigError as e:
        print(f"\n{APP_NAME} cannot start - configuration problem:\n")
        print(str(e))
        print()
        return 2

    configure_logging(settings)
    for warning in settings.warnings:
        logger.warning("config: %s", warning)

    if args.check:
        return run_self_check(settings, no_analysis=args.no_analysis)

    if args.list_feeds:
        print(f"\nConfigured feeds ({len(settings.feeds)}):")
        print("=" * 60)
        for i, feed in enumerate(settings.feeds, 1):
            print(f"  {i:2d}. {feed.name}")
            print(f"      {feed.url}")
        print("=" * 60)
        return 0

    if args.stats:
        db = Database(settings.db_path)
        runs = db.get_recent_runs(10)

        print("\nRecent Runs:")
        print("=" * 80)
        if not runs:
            print("  No runs recorded yet.")
        else:
            for run in runs:
                if run['analysis_status'] or run['analyses_done']:
                    summaries = str(run['analyses_done'])
                else:
                    summaries = "-"
                print(f"  {run['run_at'][:19]} | Feeds: {run['feeds_ok']}/{run['feeds_total']} OK | "
                      f"Articles: {run['articles_total']} total, {run['articles_matched']} matched | "
                      f"Summaries: {summaries}")
                if run['analysis_status']:
                    print(f"      {run['analysis_status']}")
        print("=" * 80)
        return 0

    if args.analyze_only:
        if not HAS_PAPER_ACCESS:
            print("Error: paper_access module required for analysis")
            return 2
        if not settings.has_api_key():
            print("Error: no API key found in .env")
            return 2

        try:
            accessor = HKULProxyAccessor()
            if settings.proxy.enabled and not accessor.is_authenticated():
                print("\nInstitutional login required")
                print("=" * 60)
                if not accessor.authenticate():
                    print("Authentication failed. Cannot access paper.")
                    return 2

            summarizer = get_summarizer(model=settings.analysis.model)
            print(f"\nUsing {settings.analysis.model} via {summarizer.mode} API...")
            print(f"\nAnalyzing: {args.analyze_only}")
            content, error = accessor.fetch_paper_content(
                args.analyze_only, use_proxy=settings.proxy.enabled)

            if content:
                print(f"Fetched {len(content)} characters of content\n")
                analysis = summarizer.analyze_paper("Single Paper Analysis", content)
                if analysis:
                    print(json.dumps(analysis.to_dict(), indent=2))
                    return 0
                print(f"Analysis failed: {summarizer.last_error or 'unknown error'}")
                return 1
            print(f"Failed to fetch content: {error}")
            return 1
        except (EOFError, KeyboardInterrupt, OSError, RuntimeError):
            print("\nLogin cancelled (no interactive terminal).")
            return 1
        except Exception as e:
            print(f"Error: {e}")
            return 1

    if args.schedule:
        return run_scheduled(settings, args.max_analyses)

    # Normal single run
    app = JournalBrief(enable_analysis=not args.no_analysis, settings=settings)
    result = app.run(max_analyses=args.max_analyses, redo=args.redo)

    stats = result['stats']
    print("\nSummary:")
    print(f"  Feeds:      {stats['feeds_ok']}/{stats['feeds_total']} OK "
          f"({stats['feeds_failed']} failed)")
    print(f"  Scanned:    {stats['articles_total']} articles")
    print(f"  Matched:    {stats['articles_matched']} articles")
    print(f"  Summarized: {stats['analyses_done']}/{stats['articles_matched']} "
          f"({stats['analysis_status']})")
    print(f"  Report:     {result['html_path']}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

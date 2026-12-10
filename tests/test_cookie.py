"""Cookie cache TTL behaviour ([proxy].cookie_ttl_hours)."""

import pickle
from datetime import datetime, timedelta

import paper_access


def _write_cookie(path, when):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        pickle.dump({"cookies": {"session": "abc"}, "timestamp": when.isoformat()}, handle)


def test_fresh_cookie_is_loaded(write_config):
    _, loaded = write_config(ttl="24")
    _write_cookie(loaded.cookie_path, datetime.now() - timedelta(hours=2))

    assert paper_access.load_cached_cookies() == {"session": "abc"}


def test_expired_cookie_is_ignored(write_config):
    _, loaded = write_config(ttl="24")
    _write_cookie(loaded.cookie_path, datetime.now() - timedelta(hours=30))

    assert paper_access.load_cached_cookies() is None


def test_longer_ttl_keeps_older_cookie(write_config):
    _, loaded = write_config(ttl="72")
    _write_cookie(loaded.cookie_path, datetime.now() - timedelta(hours=30))

    assert paper_access.load_cached_cookies() == {"session": "abc"}


def test_short_ttl_expires_quickly(write_config):
    _, loaded = write_config(ttl="0.5")
    _write_cookie(loaded.cookie_path, datetime.now() - timedelta(hours=1))

    assert paper_access.load_cached_cookies() is None


def test_future_timestamp_is_rejected(write_config):
    _, loaded = write_config(ttl="24")
    _write_cookie(loaded.cookie_path, datetime.now() + timedelta(hours=5))

    assert paper_access.load_cached_cookies() is None


def test_missing_cookie_file_returns_none(write_config):
    write_config()
    assert paper_access.load_cached_cookies() is None

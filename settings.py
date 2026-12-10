#!/usr/bin/env python3
"""Configuration loading and validation for JournalBrief.

Users edit ``config.toml`` (settings) and ``.env`` (secrets). This module is the
only place that reads them, and it is responsible for turning human-friendly
values into validated settings plus absolute paths.

Design goals:
  * Fail with a readable message naming the file and key, never a traceback.
  * Resolve every relative path against the project folder, not the current
    working directory (Windows shortcuts / Task Scheduler / double-clicked .bat).
  * Never crash on import: ``get_settings()`` is called by the CLI, not at
    module import time, so ``--help`` and tests still work with a broken config.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROJECT_ROOT = Path(__file__).resolve().parent
APP_NAME = "JournalBrief"
APP_AUTHOR = "Zoe SONG, The University of Hong Kong"
VERSION = "2.0.3"
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.toml"
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"

LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
BROWSERS = {"chrome", "edge", "firefox"}
SCHEDULE_DAYS = {"daily", "weekdays"}
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

# Values shipped in .env.example; treated as "no key" so users notice immediately.
PLACEHOLDER_KEYS = {
    "",
    "your-api-key-here",
    "paste-your-key-here",
    "your-key",
    "your-key-here",
    "changeme",
}


class ConfigError(Exception):
    """Raised when config.toml / .env is missing or invalid."""


@dataclass
class GeneralSettings:
    timezone: str = "Asia/Singapore"
    output_dir: str = "output"
    database: str = "journalbrief.db"
    log_file: str = "journalbrief.log"
    log_level: str = "INFO"


@dataclass
class NetworkSettings:
    request_timeout: float = 30.0
    delay_between_feeds: float = 1.0
    user_agent: str = f"{APP_NAME}/2.0"


@dataclass
class AnalysisSettings:
    enabled: bool = True
    model: str = "DeepSeek-V4.1-Flash-1017"
    max_per_run: int = 20
    delay_seconds: float = 2.0
    max_content_chars: int = 30000
    max_tokens: int = 2000
    timeout: float = 120.0
    include_figures: bool = True
    max_figures: int = 2


@dataclass
class ProxySettings:
    enabled: bool = True
    browser: str = "chrome"
    ezproxy_suffix: str = ".eproxy.lib.hku.hk"
    libkey_library_id: str = "852"
    login_test_url: str = "https://www.nature.com/articles/s41586-026-10167-6"
    cookie_file: str = ".hku_cookies.pkl"
    cookie_ttl_hours: float = 24.0
    driver_path: str = ""
    # Extra domains users may need; merged with the built-in defaults.
    no_proxy_domains: List[str] = field(default_factory=list)
    publisher_domains: List[str] = field(default_factory=list)


@dataclass
class ScheduleSettings:
    time: str = "08:00"
    days: str = "daily"


@dataclass
class Feed:
    name: str
    url: str


@dataclass
class Settings:
    general: GeneralSettings
    keywords: List[str]
    network: NetworkSettings
    analysis: AnalysisSettings
    proxy: ProxySettings
    schedule: ScheduleSettings
    feeds: List[Feed]
    config_path: Path
    warnings: List[str] = field(default_factory=list)
    api_key: Optional[str] = None
    api_base_url: Optional[str] = None

    # --- resolved paths -------------------------------------------------
    def _resolve(self, value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def output_path(self) -> Path:
        return self._resolve(self.general.output_dir)

    @property
    def db_path(self) -> Path:
        return self._resolve(self.general.database)

    @property
    def log_path(self) -> Path:
        return self._resolve(self.general.log_file)

    @property
    def cookie_path(self) -> Path:
        return self._resolve(self.proxy.cookie_file)

    # --- derived values -------------------------------------------------
    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.general.timezone)

    @property
    def api_mode(self) -> str:
        base = (self.api_base_url or "https://api.anthropic.com").rstrip("/")
        return "openai" if base.endswith("/chat/completions") else "anthropic"

    def has_api_key(self) -> bool:
        """True when a real (non-placeholder) key is configured."""
        key = (self.api_key or "").strip()
        return bool(key) and key.lower() not in PLACEHOLDER_KEYS

    def api_key_is_placeholder(self) -> bool:
        key = (self.api_key or "").strip()
        return bool(key) and key.lower() in PLACEHOLDER_KEYS


def _load_env_file(path: Path) -> Dict[str, str]:
    """Minimal .env parser used when python-dotenv is unavailable."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _load_toml(path: Path) -> Dict[str, Any]:
    try:
        import tomllib  # Python 3.11+
        loader = tomllib
        raw = path.read_bytes()
        return loader.loads(raw.decode("utf-8"))
    except ImportError:
        try:
            import tomli  # Python 3.9 / 3.10
        except ImportError:
            raise ConfigError(
                "Reading config.toml requires Python 3.11+, or the 'tomli' package "
                "on older versions. Install dependencies with setup.bat / setup.sh."
            )
        return tomli.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as e:
        raise ConfigError(f"{path.name} is not valid UTF-8 text: {e}")
    except Exception as e:  # tomllib.TOMLDecodeError and friends
        raise ConfigError(f"{path.name} contains invalid TOML: {e}")


def _as_bool(value: Any, key: str, errors: List[str]) -> bool:
    if isinstance(value, bool):
        return value
    errors.append(f"'{key}' must be true or false (got {value!r})")
    return False


def _as_number(value: Any, key: str, errors: List[str], *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"'{key}' must be a number (got {value!r})")
        return minimum
    if value < minimum:
        errors.append(f"'{key}' must be >= {minimum} (got {value!r})")
        return minimum
    return float(value)


def _as_int(value: Any, key: str, errors: List[str], *, minimum: int = 0) -> int:
    number = _as_number(value, key, errors, minimum=minimum)
    return int(number)


def _as_str(value: Any, key: str, errors: List[str], *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        errors.append(f"'{key}' must be text (got {value!r})")
        return ""
    if not allow_empty and not value.strip():
        errors.append(f"'{key}' must not be empty")
    return value.strip()


def _as_str_list(value: Any, key: str, errors: List[str], *, allow_empty: bool = False) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        errors.append(f"'{key}' must be a list of text values, e.g. [\"one\", \"two\"]")
        return []
    items = [v.strip() for v in value if v.strip()]
    if not items and not allow_empty:
        errors.append(f"'{key}' must contain at least one entry")
    return items


# Keys each section accepts; anything else triggers a "unknown option" warning
# so a typo like ``max_per_run`` vs ``max_per-run`` is noticed instead of ignored.
_KNOWN_KEYS: Dict[str, set] = {
    "general": {"timezone", "output_dir", "database", "log_file", "log_level"},
    "network": {"request_timeout", "delay_between_feeds", "user_agent"},
    "analysis": {"enabled", "model", "max_per_run", "delay_seconds", "max_content_chars",
                 "max_tokens", "timeout", "include_figures", "max_figures"},
    "proxy": {"enabled", "browser", "ezproxy_suffix", "libkey_library_id", "login_test_url",
              "cookie_file", "cookie_ttl_hours", "driver_path", "no_proxy_domains",
              "publisher_domains"},
    "schedule": {"time", "days"},
}


def _check_unknown_keys(data: Dict[str, Any], warnings: List[str]) -> None:
    for section, known in _KNOWN_KEYS.items():
        values = data.get(section)
        if not isinstance(values, dict):
            continue
        for key in values:
            if key not in known:
                warnings.append(f"unknown option in [{section}]: '{key}' (ignored)")
    for key in data:
        if key not in _KNOWN_KEYS and key != "feeds" and key != "keywords":
            warnings.append(f"unknown section '[{key}]' (ignored)")

    keywords_table = data.get("keywords")
    if isinstance(keywords_table, dict):
        for key in keywords_table:
            if key != "terms":
                warnings.append(f"unknown option in [keywords]: '{key}' (ignored)")

    feeds_table = data.get("feeds")
    if isinstance(feeds_table, list):
        for index, entry in enumerate(feeds_table, 1):
            if isinstance(entry, dict):
                for key in entry:
                    if key not in {"name", "url"}:
                        warnings.append(f"unknown option in feeds entry #{index}: "
                                        f"'{key}' (ignored)")


def load_settings(config_path: Optional[Path] = None,
                  env_path: Optional[Path] = None) -> Settings:
    """Read config.toml + .env, validate, and return a Settings object.

    Raises ConfigError with a human-readable multi-line message on any problem.
    """
    config_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    env_path = Path(env_path) if env_path else DEFAULT_ENV_PATH
    warnings: List[str] = []
    errors: List[str] = []

    try:
        from dotenv import load_dotenv
        if env_path.exists():
            load_dotenv(env_path, override=False)
    except ImportError:
        for key, value in _load_env_file(env_path).items():
            os.environ.setdefault(key, value)

    if not config_path.exists():
        raise ConfigError(
            f"Configuration file not found: {config_path}\n"
            "Copy config.example.toml to config.toml and edit it, or run setup.bat / setup.sh."
        )

    data = _load_toml(config_path)
    if not isinstance(data, dict):
        raise ConfigError(f"{config_path.name} must contain TOML tables.")

    _check_unknown_keys(data, warnings)

    # --- general --------------------------------------------------------
    general_raw = data.get("general", {})
    if not isinstance(general_raw, dict):
        raise ConfigError("[general] must be a TOML table.")
    general = GeneralSettings()
    if "timezone" in general_raw:
        general.timezone = _as_str(general_raw["timezone"], "general.timezone", errors)
    if "output_dir" in general_raw:
        general.output_dir = _as_str(general_raw["output_dir"], "general.output_dir", errors)
    if "database" in general_raw:
        general.database = _as_str(general_raw["database"], "general.database", errors)
    if "log_file" in general_raw:
        general.log_file = _as_str(general_raw["log_file"], "general.log_file", errors)
    # Older installs may have relied on the original default paths.
    for key, previous in (("database", "scifeedds.db"), ("log_file", "scifeedds.log")):
        if (key not in general_raw and not (PROJECT_ROOT / getattr(general, key)).exists()
                and (PROJECT_ROOT / previous).is_file()):
            setattr(general, key, previous)
    if "log_level" in general_raw:
        general.log_level = _as_str(general_raw["log_level"], "general.log_level", errors).upper()
        if general.log_level not in LOG_LEVELS:
            errors.append(f"'general.log_level' must be one of {sorted(LOG_LEVELS)}")
    try:
        ZoneInfo(general.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        errors.append(
            f"'general.timezone' is not a known time zone: {general.timezone!r} "
            "(example: \"Europe/London\", \"America/New_York\")"
        )

    # --- network --------------------------------------------------------
    network_raw = data.get("network", {})
    if not isinstance(network_raw, dict):
        raise ConfigError("[network] must be a TOML table.")
    network = NetworkSettings()
    if "request_timeout" in network_raw:
        network.request_timeout = _as_number(network_raw["request_timeout"],
                                             "network.request_timeout", errors, minimum=1)
    if "delay_between_feeds" in network_raw:
        network.delay_between_feeds = _as_number(network_raw["delay_between_feeds"],
                                                 "network.delay_between_feeds", errors)
    if "user_agent" in network_raw:
        network.user_agent = _as_str(network_raw["user_agent"], "network.user_agent", errors,
                                     allow_empty=True)

    # --- analysis -------------------------------------------------------
    analysis_raw = data.get("analysis", {})
    if not isinstance(analysis_raw, dict):
        raise ConfigError("[analysis] must be a TOML table.")
    analysis = AnalysisSettings()
    if "enabled" in analysis_raw:
        analysis.enabled = _as_bool(analysis_raw["enabled"], "analysis.enabled", errors)
    if "model" in analysis_raw:
        analysis.model = _as_str(analysis_raw["model"], "analysis.model", errors)
    if "max_per_run" in analysis_raw:
        analysis.max_per_run = _as_int(analysis_raw["max_per_run"], "analysis.max_per_run",
                                       errors, minimum=0)
    if "delay_seconds" in analysis_raw:
        analysis.delay_seconds = _as_number(analysis_raw["delay_seconds"],
                                            "analysis.delay_seconds", errors)
    if "max_content_chars" in analysis_raw:
        analysis.max_content_chars = _as_int(analysis_raw["max_content_chars"],
                                             "analysis.max_content_chars", errors, minimum=1000)
    if "max_tokens" in analysis_raw:
        analysis.max_tokens = _as_int(analysis_raw["max_tokens"], "analysis.max_tokens",
                                      errors, minimum=100)
    if "timeout" in analysis_raw:
        analysis.timeout = _as_number(analysis_raw["timeout"], "analysis.timeout",
                                      errors, minimum=1)
    if "include_figures" in analysis_raw:
        analysis.include_figures = _as_bool(analysis_raw["include_figures"],
                                            "analysis.include_figures", errors)
    if "max_figures" in analysis_raw:
        analysis.max_figures = _as_int(analysis_raw["max_figures"], "analysis.max_figures",
                                       errors, minimum=0)

    # --- proxy ----------------------------------------------------------
    proxy_raw = data.get("proxy", {})
    if not isinstance(proxy_raw, dict):
        raise ConfigError("[proxy] must be a TOML table.")
    proxy = ProxySettings()
    if "enabled" in proxy_raw:
        proxy.enabled = _as_bool(proxy_raw["enabled"], "proxy.enabled", errors)
    if "browser" in proxy_raw:
        proxy.browser = _as_str(proxy_raw["browser"], "proxy.browser", errors).lower()
        if proxy.browser not in BROWSERS:
            errors.append(f"'proxy.browser' must be one of {sorted(BROWSERS)}")
    if "ezproxy_suffix" in proxy_raw:
        proxy.ezproxy_suffix = _as_str(proxy_raw["ezproxy_suffix"], "proxy.ezproxy_suffix", errors)
        if not proxy.ezproxy_suffix.startswith("."):
            proxy.ezproxy_suffix = "." + proxy.ezproxy_suffix
    if "libkey_library_id" in proxy_raw:
        proxy.libkey_library_id = _as_str(proxy_raw["libkey_library_id"],
                                          "proxy.libkey_library_id", errors)
    if "login_test_url" in proxy_raw:
        proxy.login_test_url = _as_str(proxy_raw["login_test_url"], "proxy.login_test_url", errors)
    if "cookie_file" in proxy_raw:
        proxy.cookie_file = _as_str(proxy_raw["cookie_file"], "proxy.cookie_file", errors)
    if "cookie_ttl_hours" in proxy_raw:
        proxy.cookie_ttl_hours = _as_number(proxy_raw["cookie_ttl_hours"],
                                            "proxy.cookie_ttl_hours", errors, minimum=0.1)
    if "driver_path" in proxy_raw:
        proxy.driver_path = _as_str(proxy_raw["driver_path"], "proxy.driver_path", errors,
                                    allow_empty=True)
    if "no_proxy_domains" in proxy_raw:
        proxy.no_proxy_domains = _as_str_list(proxy_raw["no_proxy_domains"],
                                              "proxy.no_proxy_domains", errors, allow_empty=True)
    if "publisher_domains" in proxy_raw:
        proxy.publisher_domains = _as_str_list(proxy_raw["publisher_domains"],
                                               "proxy.publisher_domains", errors, allow_empty=True)

    # --- schedule -------------------------------------------------------
    schedule_raw = data.get("schedule", {})
    if not isinstance(schedule_raw, dict):
        raise ConfigError("[schedule] must be a TOML table.")
    schedule = ScheduleSettings()
    if "time" in schedule_raw:
        schedule.time = _as_str(schedule_raw["time"], "schedule.time", errors)
        if not TIME_RE.match(schedule.time):
            errors.append("'schedule.time' must be HH:MM in 24-hour form (e.g. \"08:00\", \"18:30\")")
    if "days" in schedule_raw:
        schedule.days = _as_str(schedule_raw["days"], "schedule.days", errors).lower()
        if schedule.days not in SCHEDULE_DAYS:
            errors.append(f"'schedule.days' must be one of {sorted(SCHEDULE_DAYS)}")

    # --- keywords -------------------------------------------------------
    keywords_raw = data.get("keywords", {})
    if isinstance(keywords_raw, dict):
        keywords = _as_str_list(keywords_raw.get("terms", []), "keywords.terms", errors)
    elif isinstance(keywords_raw, list):
        keywords = _as_str_list(keywords_raw, "keywords", errors)
    else:
        keywords = []
        errors.append("[keywords] must be a table with 'terms = [...]'")

    # --- feeds ----------------------------------------------------------
    feeds_raw = data.get("feeds", [])
    feeds: List[Feed] = []
    if not isinstance(feeds_raw, list):
        errors.append("feeds must be defined as [[feeds]] blocks")
        feeds_raw = []
    for index, entry in enumerate(feeds_raw, 1):
        if not isinstance(entry, dict):
            errors.append(f"feeds entry #{index} must be a [[feeds]] table")
            continue
        name = _as_str(entry.get("name", ""), f"feeds[{index}].name", errors)
        url = _as_str(entry.get("url", ""), f"feeds[{index}].url", errors)
        if url and not url.startswith(("http://", "https://")):
            errors.append(f"feeds[{index}].url must start with http:// or https://: {url!r}")
        if name and url:
            feeds.append(Feed(name=name, url=url))
    if not feeds:
        errors.append("no feeds configured; add at least one [[feeds]] block")

    if errors:
        bullet = "\n".join(f"  - {message}" for message in errors)
        raise ConfigError(
            f"Problems found in {config_path.name}:\n{bullet}\n\n"
            "See docs/configuration.md for every option."
        )

    settings = Settings(
        general=general,
        keywords=keywords,
        network=network,
        analysis=analysis,
        proxy=proxy,
        schedule=schedule,
        feeds=feeds,
        config_path=config_path,
        warnings=warnings,
        api_key=os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_API_KEY"),
        api_base_url=os.environ.get("ANTHROPIC_BASE_URL"),
    )
    return settings


_CACHED: Optional[Settings] = None


def get_settings(config_path: Optional[Path] = None,
                 env_path: Optional[Path] = None) -> Settings:
    """Load settings once per process (or from an explicit path)."""
    global _CACHED
    if config_path is not None or _CACHED is None:
        _CACHED = load_settings(config_path, env_path)
    return _CACHED


def reset_settings_cache() -> None:
    """Clear the cached settings (used by tests)."""
    global _CACHED
    _CACHED = None


def configure_logging(settings: Settings) -> None:
    """Configure root logging to stderr and the configured log file."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.general.log_level, logging.INFO))
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s",
                                  datefmt="%Y-%m-%d %H:%M:%S")
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    root.addHandler(stream)

    try:
        settings.log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(settings.log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as e:  # read-only folder etc.; keep console logging alive
        print(f"Warning: could not open log file {settings.log_path}: {e}", file=sys.stderr)


def configure_console() -> None:
    """Make Unicode safe on Windows consoles (cp1252/cp437 cannot print ₂ etc.)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

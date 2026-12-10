#!/usr/bin/env python3
"""
Paper access module using HKUL EZproxy.

Uses HKU Library EZproxy (URL rewriting) to access paywalled scientific papers.
Example: https://www.nature.com/articles/... → https://www-nature-com.eproxy.lib.hku.hk/articles/...

Authentication: Opens a browser for user to login manually, then extracts cookies.
Cookies are cached for the session and reused.
"""

import json
import math
import re
import time
import logging
import pickle
from typing import Optional, Dict, Tuple, List
from urllib.parse import quote, unquote, urlparse, urljoin
from datetime import datetime
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup

from settings import get_settings

logger = logging.getLogger(__name__)


# Constants
MIN_RESPONSE_LENGTH = 1000
MIN_CONTENT_LENGTH = 200
MAX_CONTENT_SIZE = 50000
REQUEST_DELAY = 1
MAX_CAPTION_LENGTH = 500
JOURNAL_OF_INFECTION_DOI = "10.1016/j.jinf."
JOURNAL_OF_INFECTION_PII = re.compile(r"(?<!\w)S01634453\d{7}[\dX](?!\w)", re.I)

# Built-in defaults; users can extend these in config.toml ([proxy] section).
DEFAULT_NO_PROXY_DOMAINS = {
    'medrxiv.org',
    'biorxiv.org',
    'arxiv.org',
    'ncbi.nlm.nih.gov',  # PubMed Central
    'pmc.ncbi.nlm.nih.gov',
    'plos.org',  # PLOS is open access
    'journals.plos.org',
}

DEFAULT_PUBLISHER_DOMAINS = {
    'nature.com', 'science.org', 'cell.com', 'pnas.org',
    'academic.oup.com', 'onlinelibrary.wiley.com', 'link.springer.com',
    'sciencedirect.com', 'journals.plos.org', 'nejm.org',
    'thelancet.com', 'bmj.com', 'jamanetwork.com',
}


def _cfg():
    """Current settings (raises ConfigError with a readable message if invalid)."""
    return get_settings()


def get_no_proxy_domains() -> set:
    cfg = _cfg()
    return DEFAULT_NO_PROXY_DOMAINS | set(cfg.proxy.no_proxy_domains)


def get_publisher_domains() -> set:
    cfg = _cfg()
    return DEFAULT_PUBLISHER_DOMAINS | set(cfg.proxy.publisher_domains)


def _build_driver(browser: str, driver_path: str = ""):
    """Create a Selenium driver for the configured browser.

    Selenium >= 4.6 downloads the matching driver automatically (Selenium
    Manager); set proxy.driver_path to use a local executable instead.
    """
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service

    browser = browser.lower()
    service = Service(executable_path=driver_path) if driver_path else None

    if browser == "edge":
        from selenium.webdriver.edge.options import Options as EdgeOptions
        options = EdgeOptions()
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("detach", False)
        return webdriver.Edge(options=options, service=service)

    if browser == "firefox":
        from selenium.webdriver.firefox.options import Options as FirefoxOptions
        options = FirefoxOptions()
        return webdriver.Firefox(options=options, service=service)

    from selenium.webdriver.chrome.options import Options as ChromeOptions
    options = ChromeOptions()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("detach", False)
    return webdriver.Chrome(options=options, service=service)


def browser_login(article_url: str) -> Optional[Dict]:
    """Open browser for user to login, then extract cookies.

    Args:
        article_url: A sample article URL to test access

    Returns:
        Dictionary of cookies if login successful, None otherwise
    """
    try:
        import importlib.util
        if importlib.util.find_spec("selenium") is None:
            raise ImportError("selenium")
    except ImportError:
        logger.error("Selenium not installed")
        print("\n[ERROR] Selenium is required for browser authentication.")
        print("Install with: pip install -r requirements.txt")
        return None

    cfg = _cfg()
    browser = cfg.proxy.browser
    driver_path = cfg.proxy.driver_path

    print("\n" + "=" * 60)
    print("Institutional Proxy - Browser Authentication")
    print("=" * 60)
    print("\nA browser window will open.")
    print("1. Login with your institutional credentials if prompted")
    print("2. Wait until you can see the full article content")
    print("3. Press Enter in this terminal when done\n")

    try:
        driver = _build_driver(browser, driver_path)
    except Exception as e:
        logger.error(f"Failed to start {browser}: {e}")
        print(f"\n[ERROR] Could not start {browser}: {e}")
        print("Make sure that browser is installed, or set proxy.browser in config.toml.")
        print("To download drivers automatically you need internet access on first run.")
        return None

    try:
        ezproxy_url = transform_url_to_ezproxy(article_url) or cfg.proxy.login_test_url

        print(f"Opening: {ezproxy_url}")
        driver.get(ezproxy_url)

        # Wait for user to complete login
        input("\n>>> Login in the browser, then press Enter here to continue... ")

        # Extract cookies
        cookies = {}
        selenium_cookies = driver.get_cookies()

        for cookie in selenium_cookies:
            cookies[cookie['name']] = cookie['value']

        print(f"\nExtracted {len(cookies)} cookie(s)")

        # Verify access by checking page content
        page_source = driver.page_source
        if 'subscription content' in page_source.lower() or 'buy or subscribe' in page_source.lower():
            print("\n[WARNING] Paywall still detected. Login may not have succeeded.")
            print("Try logging in again or check your library access.")
        else:
            print("\n[SUCCESS] Authentication appears successful!")

        return cookies

    finally:
        driver.quit()


def transform_url_to_ezproxy(article_url: str) -> Optional[str]:
    """Transform a regular URL to this institution's EZproxy URL."""
    cfg = _cfg()
    suffix = cfg.proxy.ezproxy_suffix
    parsed = urlparse(article_url)
    domain = parsed.netloc.lower()

    if suffix and suffix in domain:
        return article_url

    is_publisher = any(p in domain for p in get_publisher_domains())

    if is_publisher:
        proxy_domain = domain.replace('.', '-') + suffix
        proxy_url = f"https://{proxy_domain}{parsed.path}"
        if parsed.query:
            proxy_url += f"?{parsed.query}"
        return proxy_url

    return None


def save_cookies(cookies: Dict) -> None:
    """Save cookies to the configured cache file."""
    cfg = _cfg()
    path = cfg.cookie_path
    data = {
        'cookies': cookies,
        'timestamp': datetime.now().isoformat()
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'wb') as f:
        pickle.dump(data, f)
    logger.info(f"Cookies saved to {path}")


def load_cached_cookies() -> Optional[Dict]:
    """Load cached cookies if younger than [proxy].cookie_ttl_hours."""
    cfg = _cfg()
    path = cfg.cookie_path
    if not path.exists():
        return None

    try:
        with open(path, 'rb') as f:
            data = pickle.load(f)

        cached_time = datetime.fromisoformat(data['timestamp'])
        age_hours = (datetime.now() - cached_time).total_seconds() / 3600.0

        if age_hours < 0:
            logger.warning("Cached cookie timestamp is in the future; ignoring it")
            return None

        if age_hours < cfg.proxy.cookie_ttl_hours:
            logger.info(f"Loaded cached cookies ({age_hours:.1f}h old, TTL "
                        f"{cfg.proxy.cookie_ttl_hours}h)")
            return data['cookies']

        logger.info(f"Cached cookies are {age_hours:.1f}h old (TTL "
                    f"{cfg.proxy.cookie_ttl_hours}h), ignoring")
        return None

    except Exception as e:
        logger.warning(f"Failed to load cached cookies: {e}")
        return None


def _sciencedirect_body_text(body: dict) -> str:
    """Extract the article body from the structured data used by ScienceDirect."""
    def render(node):
        if not isinstance(node, dict):
            return ""
        children = node.get("$$", [])
        text = "".join(render(child) for child in children) if children else node.get("_", "")
        if node.get("#name") in {"section-title", "para", "simple-para"}:
            return f"\n{text}\n"
        return text

    if not isinstance(body, dict):
        return ""
    for node in body.get("content", []):
        if isinstance(node, dict) and node.get("#name") == "body":
            return "\n".join(line.strip() for line in render(node).splitlines() if line.strip())
    return ""


class HKULProxyAccessor:
    """Access papers through HKUL EZproxy (URL rewriting)."""

    # Common DOI URL patterns
    DOI_PATTERNS = [
        r'https?://doi\.org/(.+)',
        r'https?://dx\.doi\.org/(.+)',
        r'https?://.+/doi/(.+)',
        r'https?://.+/doi/abs/(.+)',
        r'https?://.+/doi/full/(.+)',
    ]

    @property
    def publisher_domains(self) -> set:
        return get_publisher_domains()

    def __init__(self, timeout: Optional[float] = None, force_login: bool = False):
        """Initialize the proxy accessor.

        Args:
            timeout: Request timeout in seconds (default: [network].request_timeout)
            force_login: If True, always prompt for browser login
        """
        cfg = _cfg()
        self.timeout = timeout if timeout is not None else cfg.network.request_timeout
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': cfg.network.user_agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        })

        self._cookies = None
        self._sciencedirect_retry_at: Dict[str, float] = {}

        # Try to load cached cookies first (respecting [proxy].cookie_ttl_hours)
        if not force_login:
            self._cookies = load_cached_cookies()

        # Load cookies into session
        if self._cookies:
            self._load_cookies(self._cookies)

    def _load_cookies(self, cookies: Dict) -> None:
        """Load cookies into the session."""
        cfg = _cfg()
        domain = cfg.proxy.ezproxy_suffix.lstrip('.')
        for name, value in cookies.items():
            self.session.cookies.set(name, value, domain=domain)
        logger.info(f"Loaded {len(cookies)} cookies into session")

    def authenticate(self, test_url: Optional[str] = None) -> bool:
        """Perform browser-based authentication.

        Args:
            test_url: URL to open for authentication (default: [proxy].login_test_url)

        Returns:
            True if authentication successful
        """
        cookies = browser_login(test_url or _cfg().proxy.login_test_url)

        if cookies:
            self._cookies = cookies
            self._load_cookies(cookies)
            save_cookies(cookies)
            return True

        return False

    def is_authenticated(self) -> bool:
        """Check if we have valid cookies loaded."""
        return self._cookies is not None and len(self._cookies) > 0

    def extract_doi(self, url: str) -> Optional[str]:
        """Extract DOI from various URL formats."""
        for pattern in self.DOI_PATTERNS:
            match = re.search(pattern, url)
            if match:
                doi = match.group(1)
                doi = doi.strip('/')
                if '?' in doi:
                    doi = doi.split('?')[0]
                return doi
        return None

    def get_ezproxy_url(self, article_url: str) -> Optional[str]:
        """Generate HKU EZproxy URL using URL rewriting."""
        return transform_url_to_ezproxy(article_url)

    def get_libkey_url(self, article_url: str) -> Optional[str]:
        """Generate libkey.io proxy URL as fallback."""
        cfg = _cfg()
        base = f"https://libkey.io/libraries/{cfg.proxy.libkey_library_id}/"
        doi = self.extract_doi(article_url)

        if doi:
            return f"{base}{doi}"

        parsed = urlparse(article_url)
        domain = parsed.netloc.lower()
        is_publisher = any(p in domain for p in self.publisher_domains)

        if is_publisher:
            return f"{base}{article_url}"

        return None

    def _get_sciencedirect(self, url: str, **kwargs) -> requests.Response:
        """Honor publisher rate limits across requests in the current run."""
        host = urlparse(url).netloc
        remaining = math.ceil(self._sciencedirect_retry_at.get(host, 0) - time.monotonic())
        if remaining > 0:
            raise ValueError(f"ScienceDirect is rate limiting this route (retry in {remaining}s)")

        response = self.session.get(url, timeout=self.timeout, **kwargs)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdigit():
                delay = int(retry_after)
            else:
                try:
                    delay = math.ceil(parsedate_to_datetime(retry_after).timestamp() - time.time())
                except (ValueError, TypeError, OverflowError):
                    delay = 60
            delay = max(1, delay)
            self._sciencedirect_retry_at[host] = time.monotonic() + delay
            raise ValueError(f"ScienceDirect returned HTTP 429 (retry in {delay}s)")
        return response

    def _fetch_sciencedirect_body(self, url: str, pii: str) -> str:
        """Read the full body delivered to the article page for the current session."""
        page = self._get_sciencedirect(url)
        if page.status_code != 200:
            raise ValueError(f"ScienceDirect article page returned HTTP {page.status_code}")
        if urlparse(page.url).netloc != urlparse(url).netloc:
            raise ValueError("ScienceDirect redirected to a login or access page")

        soup = BeautifulSoup(page.content, "html.parser")
        assignment = "window.__PRELOADED_STATE__ ="
        for script in soup.find_all("script", src=False):
            _, marker, payload = script.get_text().partition(assignment)
            if marker:
                state, _ = json.JSONDecoder().raw_decode(payload.lstrip())
                break
        else:
            raise ValueError("ScienceDirect did not return an article page")

        article = state.get("article", {})
        if article.get("pii", "").upper() != pii:
            raise ValueError("ScienceDirect returned a different article")

        text = _sciencedirect_body_text(state.get("body"))
        if len(text) < MIN_CONTENT_LENGTH:
            entitlement = article.get("articleEntitlement", {})
            token = article.get("entitledToken")
            if not (
                entitlement.get("entitled")
                and isinstance(token, str) and token
                and article.get("ajaxLinks", {}).get("body")
            ):
                raise ValueError("ScienceDirect did not offer full text for this session")

            # The article page grants this short-lived token to its own body
            # request. Keep it on the same host and out of logs and redirects.
            response = self._get_sciencedirect(
                urljoin(url, f"/sdfe/arp/pii/{pii}/body"),
                params={"entitledToken": token},
                headers={"Accept": "application/json", "Referer": page.url},
                allow_redirects=False,
            )
            if response.status_code != 200:
                raise ValueError(f"ScienceDirect article body returned HTTP {response.status_code}")
            text = _sciencedirect_body_text(response.json())

        if len(text) < MIN_CONTENT_LENGTH:
            raise ValueError("ScienceDirect did not return a complete article body")
        return text[:MAX_CONTENT_SIZE]

    def _fetch_journal_of_infection(
        self, doi: str, use_proxy: bool
    ) -> Tuple[Optional[str], Optional[str]]:
        try:
            response = self.session.get(
                "https://doi.org/" + quote(unquote(doi), safe="/"), timeout=self.timeout
            )
        except requests.RequestException as exc:
            return None, f"Journal of Infection DOI resolution failed ({type(exc).__name__})"

        publisher = urlparse(response.url)
        pii = JOURNAL_OF_INFECTION_PII.search(re.sub(r"[-()]", "", unquote(publisher.path)))
        if not pii or publisher.hostname not in {
            "linkinghub.elsevier.com", "www.sciencedirect.com", "www.journalofinfection.com"
        }:
            return None, f"Journal of Infection DOI did not resolve to a publisher article (HTTP {response.status_code})"

        article_id = pii.group().upper()
        url = f"https://www.sciencedirect.com/science/article/pii/{article_id}"
        candidates = [("direct", url)]
        proxy_url = self.get_ezproxy_url(url) if use_proxy else None
        if proxy_url:
            candidates.insert(0, ("institutional proxy", proxy_url))

        errors = []
        for route, candidate in candidates:
            try:
                text = self._fetch_sciencedirect_body(candidate, article_id)
            except (requests.RequestException, ValueError) as exc:
                # Request URLs and JSON decoder errors may contain access tokens.
                detail = str(exc) if type(exc) is ValueError else type(exc).__name__
                errors.append(f"{route}: {detail}")
            else:
                logger.info("Fetched Journal of Infection article body via %s", route)
                return text, None

        return None, " | ".join(errors)

    def fetch_paper_content(self, article_url: str, use_proxy: bool = True) -> Tuple[Optional[str], Optional[str]]:
        """Fetch paper content, optionally through HKUL proxy.

        Returns:
            (content, error_message) tuple
        """
        doi = self.extract_doi(article_url)
        if doi and doi.lower().startswith(JOURNAL_OF_INFECTION_DOI):
            return self._fetch_journal_of_infection(doi, use_proxy)

        urls_to_try = []

        # Clean URL for specific domains that don't handle query params well
        parsed = urlparse(article_url)
        domain = parsed.netloc.lower()

        # medrxiv/biorxiv URLs should not have query parameters for content access
        if any(d in domain for d in ['medrxiv.org', 'biorxiv.org']):
            if parsed.query:
                article_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
                logger.info(f"Stripped query params from {domain} URL")

        # Check if domain should skip proxy (open access)
        skip_proxy = any(np in domain for np in get_no_proxy_domains())

        if use_proxy and not skip_proxy:
            # Try HKU EZproxy first (URL rewriting)
            ezproxy_url = self.get_ezproxy_url(article_url)
            if ezproxy_url:
                urls_to_try.append(('HKU EZproxy', ezproxy_url))

            # Try libkey.io as fallback
            libkey_url = self.get_libkey_url(article_url)
            if libkey_url:
                urls_to_try.append(('libkey.io', libkey_url))

        # Always try original URL as last resort (or first for open access)
        urls_to_try.append(('direct', article_url))

        last_error = None

        for method, url in urls_to_try:
            try:
                logger.info(f"Fetching via {method}: {url[:80]}...")

                response = self.session.get(url, timeout=self.timeout, allow_redirects=True)
                response.raise_for_status()

                if len(response.text) < MIN_RESPONSE_LENGTH:
                    last_error = f"{method}: Response too short, likely blocked"
                    continue

                try:
                    soup = BeautifulSoup(response.text, 'lxml')
                except Exception:
                    soup = BeautifulSoup(response.text, 'html.parser')

                for element in soup(['script', 'style', 'nav', 'footer', 'header']):
                    element.decompose()

                content_selectors = [
                    'article',
                    '[class*="article"]',
                    '[class*="content"]',
                    '[class*="paper"]',
                    '[class*="abstract"]',
                    'main',
                ]

                content_parts = []
                for selector in content_selectors:
                    elements = soup.select(selector)
                    for elem in elements:
                        text = elem.get_text(separator=' ', strip=True)
                        if len(text) > MIN_CONTENT_LENGTH:
                            content_parts.append(text)

                if content_parts:
                    full_content = '\n\n'.join(content_parts)
                    full_content = re.sub(r'\s+', ' ', full_content)
                    if len(full_content) > MAX_CONTENT_SIZE:
                        full_content = full_content[:MAX_CONTENT_SIZE]

                    logger.info(f"Successfully fetched content via {method}")
                    return full_content, None

                last_error = f"{method}: Could not extract article content"

            except requests.exceptions.Timeout:
                last_error = f"{method}: Request timed out"
            except requests.exceptions.RequestException as e:
                last_error = f"{method}: Request failed: {str(e)}"
            except Exception as e:
                last_error = f"{method}: Error: {str(e)}"

            time.sleep(REQUEST_DELAY)

        return None, last_error or "Unknown error"

    def extract_figures(self, article_url: str, use_proxy: bool = True) -> List[Dict[str, Optional[str]]]:
        """Extract figure URLs from paper (for key figures).

        Tries the proxy URL first, then the publisher's direct URL, so figures are
        still found when no institutional login is cached.

        Returns list of dicts with 'url', 'caption', 'figure_num'.
        """
        cfg = _cfg()
        if cfg.analysis.max_figures <= 0:
            return []

        urls: List[str] = []
        if use_proxy:
            ezproxy_url = self.get_ezproxy_url(article_url)
            if ezproxy_url:
                urls.append(ezproxy_url)
        urls.append(article_url)

        for fetch_url in urls:
            figures = self._extract_figures_from(fetch_url)
            if figures:
                return figures[:cfg.analysis.max_figures]

        return []

    def _extract_figures_from(self, fetch_url: str) -> List[Dict[str, Optional[str]]]:
        """Parse <figure> elements from one page; empty list on any failure."""
        try:
            response = self.session.get(fetch_url, timeout=self.timeout, allow_redirects=True)
            response.raise_for_status()

            try:
                soup = BeautifulSoup(response.text, 'lxml')
            except Exception:
                soup = BeautifulSoup(response.text, 'html.parser')
            figures = []

            for fig in soup.find_all('figure'):
                img = fig.find('img')
                if img and img.get('src'):
                    caption = fig.find('figcaption')
                    caption_text = caption.get_text(strip=True) if caption else ''

                    fig_num = None
                    if caption_text:
                        match = re.search(r'Figure\s*(\d+)', caption_text, re.IGNORECASE)
                        if match:
                            fig_num = match.group(1)

                    img_url = img['src']
                    if not img_url.startswith('http'):
                        img_url = urljoin(fetch_url, img_url)

                    if 'icon' not in img_url.lower() and 'logo' not in img_url.lower():
                        figures.append({
                            'url': img_url,
                            'caption': caption_text[:MAX_CAPTION_LENGTH] if caption_text else '',
                            'figure_num': fig_num
                        })

            return figures

        except Exception as e:
            logger.error(f"Failed to extract figures from {fetch_url}: {e}")
            return []


def test_proxy():
    """Test the proxy accessor with browser authentication."""
    print("=" * 60)
    print("HKU EZproxy Paper Access Test")
    print("=" * 60)

    # Create accessor (will try to load cached cookies)
    accessor = HKULProxyAccessor()

    # Check if we have cached cookies
    if accessor.is_authenticated():
        print("\n[CACHED] Using cookies from earlier today")
    else:
        print("\n[LOGIN REQUIRED] No valid cached cookies found")
        if not accessor.authenticate():
            print("\n[FAILED] Authentication failed")
            return

    # Test URL
    test_url = "https://www.nature.com/articles/s41586-026-10167-6"

    print(f"\nTesting with: {test_url}")
    ezproxy_url = accessor.get_ezproxy_url(test_url)
    print(f"EZproxy URL: {ezproxy_url}")

    print("\nFetching paper content...")
    content, error = accessor.fetch_paper_content(test_url)

    if content:
        print(f"\n[SUCCESS] Got {len(content)} characters")

        # Check for paywall
        paywall_found = False
        if 'subscription content' in content.lower():
            print("[WARNING] Contains 'subscription content'")
            paywall_found = True
        if 'access through your institution' in content.lower():
            print("[WARNING] Contains access prompt")
            paywall_found = True
        if 'buy or subscribe' in content.lower():
            print("[WARNING] Contains buy/subscribe prompt")
            paywall_found = True

        if not paywall_found:
            print("[OK] No paywall detected - full access!")

        print("\nContent preview (first 1000 chars):")
        print("-" * 40)
        print(content[:1000])
    else:
        print(f"\n[FAILED] {error}")


if __name__ == "__main__":
    test_proxy()

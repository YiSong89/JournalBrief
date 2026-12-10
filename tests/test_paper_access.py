import json

import requests

from paper_access import HKULProxyAccessor


DOI_URL = "https://doi.org/10.1016/j.jinf.2000.000001"
PII = "S0163445300000010"
PUBLISHER_URL = f"https://www.sciencedirect.com/science/article/pii/{PII}"


def reply(url, content=b"", status=200):
    response = requests.Response()
    response.url = url
    response._content = content
    response.status_code = status
    return response


def test_journal_of_infection_follows_doi_and_fetches_article_body(write_config, monkeypatch):
    write_config()
    accessor = HKULProxyAccessor()
    proxy_url = accessor.get_ezproxy_url(PUBLISHER_URL)
    body_url = proxy_url.split("/science/", 1)[0] + f"/sdfe/arp/pii/{PII}/body"
    state = {
        "article": {
            "pii": PII,
            "entitledToken": "example-session-token",
            "articleEntitlement": {"entitled": True},
            "ajaxLinks": {"body": True},
        },
        "body": {},
    }
    article_page = f"<script>window.__PRELOADED_STATE__ = {json.dumps(state)};</script>"
    paragraph = "This paragraph belongs to the main article body. " * 5
    body = {
        "content": [{"#name": "body", "$$": [
            {"#name": "section-title", "_": "Methods"},
            {"#name": "para", "_": paragraph},
        ]}],
    }
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        if url == DOI_URL:
            return reply(f"https://linkinghub.elsevier.com/retrieve/pii/{PII}")
        if url == proxy_url:
            return reply(url, article_page.encode())
        assert url == body_url
        assert kwargs["params"] == {"entitledToken": "example-session-token"}
        assert kwargs["allow_redirects"] is False
        return reply(url, json.dumps(body).encode())

    monkeypatch.setattr(accessor.session, "get", get)

    text, error = accessor.fetch_paper_content(DOI_URL)

    assert calls == [DOI_URL, proxy_url, body_url]
    assert error is None
    assert text == f"Methods\n{paragraph.strip()}"


def test_journal_of_infection_does_not_treat_abstract_as_full_text(write_config, monkeypatch):
    write_config()
    accessor = HKULProxyAccessor()
    state = {"article": {"pii": PII, "articleEntitlement": {"entitled": False}}}
    page = f"""
    <article><div id="abstracts">{"An abstract, without the main text. " * 15}</div></article>
    <script>window.__PRELOADED_STATE__ = {json.dumps(state)};</script>
    """

    def get(url, **kwargs):
        if url == DOI_URL:
            return reply(f"https://linkinghub.elsevier.com/retrieve/pii/{PII}")
        assert url == PUBLISHER_URL
        return reply(url, page.encode())

    monkeypatch.setattr(accessor.session, "get", get)

    text, error = accessor.fetch_paper_content(DOI_URL, use_proxy=False)

    assert text is None
    assert "did not offer full text" in error


def test_journal_of_infection_honors_rate_limit_for_later_articles(write_config, monkeypatch):
    write_config()
    accessor = HKULProxyAccessor()
    publisher_calls = []

    def get(url, **kwargs):
        if url == DOI_URL:
            return reply(f"https://linkinghub.elsevier.com/retrieve/pii/{PII}")
        publisher_calls.append(url)
        response = reply(url, status=429)
        response.headers["Retry-After"] = "120"
        return response

    monkeypatch.setattr(accessor.session, "get", get)

    assert accessor.fetch_paper_content(DOI_URL, use_proxy=False) == (
        None, "direct: ScienceDirect returned HTTP 429 (retry in 120s)"
    )
    text, error = accessor.fetch_paper_content(DOI_URL, use_proxy=False)
    assert text is None
    assert "is rate limiting this route" in error
    assert publisher_calls == [PUBLISHER_URL]

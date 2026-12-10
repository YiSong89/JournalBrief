"""RSS response validation and PubMed entry handling."""

import pytest
import requests

from journalbrief import FeedFetcher, KeywordFilter


def serve_feed(monkeypatch, content):
    response = requests.Response()
    response.status_code = 200
    response._content = content.encode()
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)


@pytest.mark.parametrize(
    ("body", "expected_error"),
    [
        ("<html><title>Access denied</title></html>", True),
        ('<rss version="2.0"><channel><title>Empty</title></channel></rss>', False),
    ],
)
def test_distinguishes_invalid_response_from_empty_feed(
    write_config, monkeypatch, body, expected_error
):
    _, settings = write_config()
    serve_feed(monkeypatch, body)

    articles, error = FeedFetcher(settings).fetch("https://example.org/feed", "Example")

    assert articles == []
    assert bool(error) == expected_error


@pytest.mark.parametrize(
    ("identifier", "expected_url"),
    [("doi:10.1234/example", "https://doi.org/10.1234/example"),
     ("", "https://pubmed.ncbi.nlm.nih.gov/12345/")],
)
def test_pubmed_uses_full_abstract_and_stable_article_link(
    write_config, monkeypatch, identifier, expected_url
):
    _, settings = write_config()
    serve_feed(monkeypatch, f"""
        <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"
             xmlns:content="http://purl.org/rss/1.0/modules/content/">
          <channel>
            <title>Journal of Infection</title>
            <item>
              <title>A recent study</title>
              <guid isPermaLink="false">pubmed:12345</guid>
              <link>https://pubmed.ncbi.nlm.nih.gov/12345/?ff=varies</link>
              <dc:identifier>{identifier}</dc:identifier>
              <description>Short preview...</description>
              <content:encoded><![CDATA[
                <div><p>Citation metadata</p><p><b>ABSTRACT</b></p>
                <p>We studied <i>influenza</i> A.</p><p>PMID: 12345</p></div>
              ]]></content:encoded>
            </item>
          </channel>
        </rss>
    """.strip())

    articles, error = FeedFetcher(settings).fetch(
        "https://pubmed.ncbi.nlm.nih.gov/rss/search/example/", "Journal of Infection"
    )

    assert error is None
    assert len(articles) == 1
    assert articles[0]["link"] == expected_url
    assert articles[0]["summary"] == "We studied influenza A."
    assert KeywordFilter(["influenza A"]).filter_article(articles[0]) == ["influenza a"]

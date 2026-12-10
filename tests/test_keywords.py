"""Keyword filtering behaviour (unchanged semantics)."""

from journalbrief import KeywordFilter


def test_matches_any_term_case_insensitively():
    keyword_filter = KeywordFilter(["influenza", "Phylogenetics"])
    assert keyword_filter.matches("Novel INFLUENZA strain") == ["influenza"]
    assert keyword_filter.matches("A phylogenetics study") == ["phylogenetics"]


def test_multi_word_phrases_match():
    keyword_filter = KeywordFilter(["virus evolution", "molecular epidemiology"])
    assert keyword_filter.matches("Virus evolution of H3N2") == ["virus evolution"]


def test_filter_article_combines_title_and_summary():
    keyword_filter = KeywordFilter(["influenza", "respiratory virus"])
    article = {"title": "Neutral title", "summary": "About respiratory virus surveillance"}
    assert keyword_filter.filter_article(article) == ["respiratory virus"]


def test_non_matching_article_returns_none():
    keyword_filter = KeywordFilter(["influenza"])
    assert keyword_filter.filter_article({"title": "Coral reefs", "summary": "Ocean"}) is None


def test_empty_input_is_safe():
    keyword_filter = KeywordFilter(["influenza"])
    assert keyword_filter.matches("") == []
    assert keyword_filter.filter_article({}) is None

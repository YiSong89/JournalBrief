"""Figure extraction falls back to the direct publisher URL."""

import paper_access


def test_falls_back_to_direct_url(write_config, monkeypatch):
    write_config()
    accessor = paper_access.HKULProxyAccessor()
    seen = []

    monkeypatch.setattr(accessor, "get_ezproxy_url",
                        lambda url: "https://www-nature-com.eproxy.lib.hku.hk/x")
    monkeypatch.setattr(
        accessor, "_extract_figures_from",
        lambda url: seen.append(url) or (
            [{"url": "https://example.org/fig.png", "caption": "", "figure_num": "1"}]
            if "eproxy" not in url else []))

    figures = accessor.extract_figures("https://www.nature.com/x")

    assert len(seen) == 2
    assert figures[0]["url"] == "https://example.org/fig.png"


def test_figure_count_is_capped(write_config, monkeypatch):
    write_config()
    accessor = paper_access.HKULProxyAccessor()
    many = [{"url": f"https://example.org/{i}.png", "caption": "", "figure_num": str(i)}
            for i in range(5)]
    monkeypatch.setattr(accessor, "_extract_figures_from", lambda url: many)

    assert len(accessor.extract_figures("https://example.org/x", use_proxy=False)) == 2


def test_zero_figures_disables_extraction(write_config, monkeypatch):
    write_config()
    loaded = paper_access._cfg()
    loaded.analysis.max_figures = 0
    accessor = paper_access.HKULProxyAccessor()
    monkeypatch.setattr(accessor, "_extract_figures_from",
                        lambda url: (_ for _ in ()).throw(AssertionError("should not fetch")))

    assert accessor.extract_figures("https://example.org/x") == []

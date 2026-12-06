from app.ingest import cookies


def test_cookie_header_domain_match(tmp_path, monkeypatch):
    monkeypatch.setattr(cookies, "DIR", tmp_path / "secrets" / "sources")
    txt = "# Netscape HTTP Cookie File\n.spiegel.de\tTRUE\t/\tTRUE\t0\tsession\tabc\n#HttpOnly_www.spiegel.de\tFALSE\t/\tTRUE\t0\tauth\txyz\n.other.de\tTRUE\t/\tTRUE\t0\tx\t1\n"
    assert cookies.save(7, txt) == 3
    h = cookies.header_for(7, "https://www.spiegel.de/politik/a.html")
    assert h == {"Cookie": "session=abc; auth=xyz"}
    assert cookies.header_for(7, "https://example.com/") == {}
    cookies.delete(7)
    assert not cookies.exists(7)


def test_study_summary_and_abstract():
    from app.research.studies import _public_url, abstract, summarize

    assert abstract({"Hallo": [0], "Welt": [1], "schöne": [2]}) == "Hallo Welt schöne"
    w = {
        "id": "https://openalex.org/W1", "title": "T", "publication_year": 2024, "type": "preprint", "is_retracted": True,
        "authorships": [{"author": {"display_name": f"A{i}"}, "institutions": [{"display_name": "Uni X"}]} for i in range(6)],
        "primary_location": {"source": {"display_name": "SSRN", "type": "repository"}, "landing_page_url": "https://x"},
        "open_access": {"is_oa": True, "oa_url": "https://x.pdf"}, "abstract_inverted_index": {"Text": [0]},
        "citation_normalized_percentile": {"value": 0.889}, "study_designs": [{"id": "https://openalex.org/study-designs/observational-study"}],
    }
    s = summarize(w)
    assert s["id"] == "W1" and s["retracted"] and not s["peer_reviewed_venue"]
    assert s["authors"][-1] == "et al." and len(s["authors"]) == 5 and s["institutions"] == ["Uni X"]
    assert s["citation_percentile"] == 89
    assert s["evidence"] == {"level": 4, "designs": ["Beobachtungsstudie"], "strength": "begrenzt (Zusammenhang, nicht unbedingt Ursache)", "peer_review": "nein (Preprint)"}
    assert not _public_url("http://127.0.0.1/x") and not _public_url("file:///etc/passwd") and not _public_url("http://10.0.0.1/")


def test_study_oa_candidates_pdf_first():
    from app.research.studies import _oa_candidates

    w = {"best_oa_location": {"landing_page_url": "https://a/page"}, "open_access": {"oa_url": "https://a/page"},
         "locations": [{"is_oa": True, "pdf_url": "https://repo/x.pdf", "landing_page_url": "https://repo/x"}, {"is_oa": False, "pdf_url": "https://paywall.pdf"}]}
    assert _oa_candidates(w) == ["https://repo/x.pdf", "https://a/page", "https://repo/x"]


def test_primary_helpers():
    from app.research.primary import _aw_url, _strip

    assert _aw_url("https://api.abgeordnetenwatch.de/profile/x") == "https://www.abgeordnetenwatch.de/profile/x"
    assert _strip("<p>Hallo&nbsp;<b>Welt</b></p>") == "Hallo Welt"


def test_tool_labels():
    from app.chat.tools import label_for

    assert label_for("read_url", {"url": "https://correctiv.org/x"}) == "Lese Webseite: correctiv.org"
    assert label_for("parliament_votes", {"query": "Mindestlohn"}) == "Suche Abstimmungen: Mindestlohn"
    assert label_for("topic_overview", {}) == "Lese Themenübersicht"

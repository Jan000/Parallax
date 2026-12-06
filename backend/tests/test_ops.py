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

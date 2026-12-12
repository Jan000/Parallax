

def test_web_tools():
    from app.chat.agent import web_tools

    assert web_tools(0) == []
    t = web_tools(5)[0]
    assert t["name"] == "web_search" and t["max_uses"] == 5 and t["allowed_callers"] == ["direct"]


def test_satellite_tool_registered():
    from app.chat import tools as T

    assert "satellite_catalog" in T.BY_NAME
    assert T.label_for("satellite_catalog", {"query": "RISAT-1"}) == "Suche im Satellitenkatalog: RISAT-1"


def test_assistant_text_with_citation_blocks():
    from app.api.chat import assistant_text

    blocks = [
        {"type": "thinking", "thinking": "…"},
        {"type": "text", "text": "Ich suche."},
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "RISAT-1"}},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "content": []},
        {"type": "text", "text": "Laut ISRO "},
        {"type": "text", "text": "trat RISAT-1 am 5. Dezember ein", "citations": [{"url": "https://x"}]},
        {"type": "text", "text": "."},
    ]
    assert assistant_text(blocks) == "Ich suche.\n\nLaut ISRO trat RISAT-1 am 5. Dezember ein."


def test_render_hides_claim_instructions():
    from types import SimpleNamespace

    from app.api.chat import render
    from app.chat.agent import CLAIM_PROMPT

    m = SimpleNamespace(id=1, role="user", created_at=None, content=[{"type": "text", "text": CLAIM_PROMPT + "(Herkunft laut Nutzer: msn)\n„Satellit abgestürzt“"}])
    assert render([m], [])[0]["text"] == "(Herkunft laut Nutzer: msn)\n„Satellit abgestürzt“"


def test_depth_and_review_helpers():
    from app.chat.agent import DEPTHS, REVIEW_MARK, ReviewGap, depth_block, depth_of, review_message, review_points

    assert depth_of("", "tief") == "tief" and depth_of("schnell", "tief") == "schnell" and depth_of("", "x") == "gruendlich"
    assert depth_block("tief")["text"].startswith("[Recherchetiefe: tief]")
    assert DEPTHS["schnell"]["reviews"] == 0 and DEPTHS["tief"]["reviews"] > DEPTHS["gruendlich"]["reviews"]
    msg = review_message([ReviewGap(point="Destatis-Zahl nur aus Medien", action="destatis_table 23211-0002"), ReviewGap(point="Nur Abstract", action="get_study")])
    assert msg.startswith(REVIEW_MARK)
    assert review_points(msg) == ["Destatis-Zahl nur aus Medien", "Nur Abstract"]


def test_render_review_replaces_draft():
    from types import SimpleNamespace

    from app.api.chat import render
    from app.chat.agent import ReviewGap, depth_block, review_message

    msgs = [
        SimpleNamespace(id=1, role="user", created_at=None, content=[depth_block("gruendlich"), {"type": "text", "text": "Frage?"}]),
        SimpleNamespace(id=2, role="assistant", created_at=None, cost_eur=0, verification=None, content=[{"type": "text", "text": "Entwurf"}]),
        SimpleNamespace(id=3, role="user", created_at=None, cost_eur=0, content=[{"type": "text", "text": review_message([ReviewGap(point="Zahl prüfen", action="read_url")])}]),
        SimpleNamespace(id=31, role="assistant", created_at=None, cost_eur=0, verification=None, content=[{"type": "tool_use", "id": "t1", "name": "read_url", "input": {}}]),
        SimpleNamespace(id=32, role="user", created_at=None, cost_eur=0, content=[{"type": "tool_result", "tool_use_id": "t1", "content": "x"}]),
        SimpleNamespace(id=4, role="assistant", created_at=None, cost_eur=0, verification=None, content=[{"type": "text", "text": "Überarbeitet"}]),
    ]
    items = render(msgs, [])
    assert items[0] == {"id": 1, "role": "user", "text": "Frage?", "created_at": None}
    assert items[1]["text"] == "" and any("überarbeitet" in t["label"] for t in items[1]["tools"])
    assert items[2]["role"] == "assistant" and items[2]["tools"][0]["label"] == "Nachrecherche: Zahl prüfen"
    assert items[-1]["text"] == "Überarbeitet" and items[-2]["text"] == ""
    # ohne überarbeitete Antwort (z. B. Abbruch) bleibt der Entwurf sichtbar
    assert render(msgs[:3], [])[1]["text"] == "Entwurf"


def test_verify_web_links_and_focus():
    from types import SimpleNamespace

    from app.verify.claims import _web_index, focus, links

    ans = "Laut [Ärzteblatt](https://www.aerzteblatt.de/news/x) und [Studie](https://doi.org/10.1/x) sowie [A](https://www.aerzteblatt.de/news/x)."
    assert links(ans) == ["https://www.aerzteblatt.de/news/x", "https://doi.org/10.1/x"]
    msgs = [SimpleNamespace(role="assistant", content=[
        {"type": "web_search_tool_result", "content": [{"url": "https://www.aerzteblatt.de/news/x", "title": "Suizidzahlen"}]},
        {"type": "tool_use", "name": "read_url", "input": {"url": "https://a.de/b"}},
    ])]
    hits, read, _blob = _web_index(msgs)
    assert hits == {"https://www.aerzteblatt.de/news/x": "Suizidzahlen"} and read == {"https://a.de/b"}
    text = "\n".join(["Füllabsatz ohne Bezug " * 20] * 30 + ["2025 starben 11.334 Menschen durch Suizid."])
    out = focus(text, ["11.334 Suizide im Jahr 2025"], limit=600)
    assert "11.334" in out and len(out) <= 600


def test_focus_number_formats():
    from app.verify.claims import focus

    txt = "\n".join(["Füllzeile ohne Bezug zur Aussage hier"] * 200 + ["| Insgesamt | 11\xa0334 | 7\xa0846 | 3\xa0488 |"])
    assert "7\xa0846" in focus(txt, ["Von 11.334 Suiziden waren 7.846 männlich"], 300)


def test_sanitize_drops_dangling_tool_calls():
    from app.chat.agent import sanitize

    msgs = [
        {"role": "user", "content": [{"type": "text", "text": "Frage"}]},
        # Sitzung 17 (12/2026): Websuche ohne Ergebnis neben einem normalen Werkzeugaufruf
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "…", "signature": "x"},
                                          {"type": "tool_use", "id": "t1", "name": "search", "input": {}},
                                          {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]},
        {"role": "assistant", "content": [{"type": "server_tool_use", "id": "s2", "name": "web_search", "input": {}},
                                          {"type": "web_search_tool_result", "tool_use_id": "s2", "content": []},
                                          {"type": "text", "text": "Antwort"}]},
        {"role": "user", "content": [{"type": "text", "text": "weiter"}]},
    ]
    out = sanitize(msgs)
    assert [b["type"] for b in out[1]["content"]] == ["thinking", "tool_use"]
    assert out[2]["content"][0]["tool_use_id"] == "t1"
    assert [b["type"] for b in out[3]["content"]] == ["server_tool_use", "web_search_tool_result", "text"]
    # Aufruf ohne Ergebnis in der Folgenachricht → Aufruf und verwaistes Ergebnis fallen weg
    bad = [msgs[0], {"role": "assistant", "content": [{"type": "tool_use", "id": "t9", "name": "x", "input": {}}]},
           {"role": "user", "content": [{"type": "text", "text": "neu"}]}]
    assert [m["role"] for m in sanitize(bad)] == ["user", "user"]
    # offene Werkzeugaufrufe der letzten Nachricht bleiben (Ergebnis folgt gleich)
    assert sanitize(bad[:2])[1]["content"][0]["id"] == "t9"

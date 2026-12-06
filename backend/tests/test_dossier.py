from types import SimpleNamespace

from app.dossier.update import DFact, DossierUpdateOut, Narrative, Position, TEvent, Change, merge_result, _date_key


def test_merge_carries_sources_and_sorts_timeline():
    last = SimpleNamespace(timeline=[{"date": "03.12.2026", "event": "alt", "article_ids": [1]}])
    prev_map = {"F1": {"text": "x", "article_ids": [1, 2]}, "N1": {"claim": "y", "article_ids": [3]}}
    out = DossierUpdateOut(
        status_summary=" Stand ",
        changes_since_last=[Change(text="neu", refs=["A1", "A9"])],
        confirmed_facts=[DFact(text="x präzisiert", refs=["A1"], prev="F1"), DFact(text="ganz neu", refs=["A2"], prev="")],
        contested_narratives=[Narrative(claim="y", positions=[Position(bubble="boulevard", position="p"), Position(bubble="erfunden", position="q")], refs=[], prev="N1")],
        new_timeline_events=[TEvent(date="01.12.2026", event="früher", refs=["A2"])],
        open_questions=["", "Frage?"],
    )
    m = merge_result(out, last, {"A1": 10, "A2": 11}, prev_map, {"boulevard"})
    assert m["status_summary"] == "Stand"
    assert m["changes_since_last"][0]["article_ids"] == [10]  # unbekannte Kurz-ID verworfen
    assert m["confirmed_facts"][0] == {"text": "x präzisiert", "article_ids": [1, 2, 10], "new": False}
    assert m["confirmed_facts"][1]["new"] is True
    assert m["contested_narratives"][0]["article_ids"] == [3]
    assert [p["bubble"] for p in m["contested_narratives"][0]["positions"]] == ["boulevard"]
    assert [e["event"] for e in m["timeline"]] == ["früher", "alt"]
    assert m["open_questions"] == ["Frage?"]


def test_date_key():
    assert _date_key("5.1.2027") > _date_key("31.12.2026")
    assert _date_key("unbekannt") > _date_key("31.12.2026")

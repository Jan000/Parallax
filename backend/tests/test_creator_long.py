"""Langform, Bilder und Parteien im Creator-Modus (ohne Netz und ohne LLM)."""
from app.creator import generate as G
from app.creator import images as I
from app.creator import longform as L
from app.creator import parties as P
from app.creator import storyboard as SB


def test_lengths_and_chapters():
    assert not G.is_long(90) and G.is_long(180)
    assert L.n_chapters(180) == 3 and L.n_chapters(600) == 5 and L.n_chapters(1200) == 8
    b = L.budget(1200)
    assert b["words"] == 2880 and b["hook_words"] <= 170 and b["outro_words"] <= 140


def test_license_filter():
    assert I.license_ok("CC BY-SA 4.0") == "CC BY-SA 4.0"
    assert I.license_ok("CC BY 2.0") == "CC BY 2.0"
    assert I.license_ok("CC0") == "CC0"
    assert I.license_ok("Public domain") == "gemeinfrei"
    for bad in ("CC BY-NC 4.0", "CC BY-ND 3.0", "CC BY-NC-SA 2.0", "Fair use", "", None):
        assert I.license_ok(bad) is None


def test_person_name_match_and_credit():
    assert I._same_person("Friedrich Merz", "Friedrich Merz")
    assert not I._same_person("Friedrich Merz", "Friedrich Merz (Unternehmer) Schmidt")
    assert not I._same_person("Lars Klingbeil", "Lars Eidinger")
    c = I.credit({"author": "Sandro Halank, Wikimedia Commons", "license": "CC BY-SA 4.0", "provider": "commons"})
    assert c == "Foto: Sandro Halank · CC BY-SA 4.0 · Wikimedia Commons"


def test_parties_order_and_colors():
    items = [{"label": "AfD"}, {"label": "CDU"}, {"label": "Die Linke"}, {"label": "SPD"}, {"label": "Bündnis 90/Die Grünen"}, {"label": "BSW"}]
    out, ok = P.ordered(items)
    assert ok and [x["label"] for x in out] == ["Die Linke", "BSW", "SPD", "Bündnis 90/Die Grünen", "CDU", "AfD"]
    assert P.color("SPD") == (227, 0, 15) and P.is_dark(P.color("CDU/CSU"))
    assert P.match("Europäische Union") is None
    _, ok2 = P.ordered([{"label": "AfD"}, {"label": "Gewerkschaften"}])
    assert not ok2  # gemischte Bezeichnungen: Reihenfolge bleibt


def test_chapter_marks_in_description():
    out = {"hook": "Einstieg " * 30, "outro": "Schluss.", "cards": [], "sources": {"S1": {"name": "A", "title": "t", "url": "https://a", "date": None}},
           "chapters": [{"title": "Vorgeschichte", "question": "?"}, {"title": "Die Folgen", "question": "?"}],
           "segments": [{"text": "x " * 60, "refs": ["S1"], "chapter": 0}, {"text": "y " * 60, "refs": ["S1"], "chapter": 1}]}
    marks = G.chapter_marks(out)
    assert marks[0] == "0:00 Einstieg" and marks[1].endswith("Vorgeschichte") and len(marks) == 3
    assert "Kapitel:" in G.description(out, out["sources"])


def test_storyboard_chunks_follow_chapters():
    segs = [{"text": "wort " * 120, "refs": ["S1"], "chapter": i // 3} for i in range(12)]
    r = {"hook": "Hallo Welt.", "segments": segs, "outro": "Ende."}
    groups = SB.chunks(r)
    assert len(groups) > 1 and groups[0][0] == "hook" and groups[-1][-1] == "outro"
    assert sum(len(g) for g in groups) == 14


def test_validate_photo_and_portrait():
    r = {"hook": "Das ist Friedrich Merz im Reichstagsgebäude.", "segments": [{"text": "Im Reichstagsgebäude wird beraten.", "refs": ["S1"]}],
         "outro": "Ende.", "sources": {"S1": {"name": "A", "title": "t"}}, "material": "Friedrich Merz (CDU) sprach im Reichstagsgebäude."}
    beats = [{"part": "seg0", "at": "Im Reichstagsgebäude", "block": "photo", "query": "Reichstag building", "label": "Reichstagsgebäude, Berlin"},
             {"part": "seg0", "at": "wird beraten", "block": "photo", "query": "pizza", "label": "Pizzeria in Neapel"},
             {"part": "hook", "at": "Friedrich Merz", "block": "portrait", "label": "Friedrich Merz", "text": "Bundeskanzler, CDU"},
             {"part": "hook", "at": "Das ist", "block": "portrait", "label": "Erika Mustermann", "text": "erfunden"}]
    ok, dropped = SB.validate(r, beats, "story")
    assert [b["block"] for b in ok] == ["portrait", "photo"]
    assert {d["reason"] for d in dropped} == {"Bildunterschrift ohne Bezug zum Material", "Name nicht im Material"}

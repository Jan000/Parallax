"""KI-Storyboard: Prüfung der Bausteine (ohne LLM) und Rendern im Storyboard-Modus."""
from app.creator import cards, geo
from app.creator import storyboard as SB
from app.creator import video as V
from tests.test_creator_video import RESULT

R = {**RESULT, "material": "- Fakt: Der Satellit wog 1,8 Tonnen [S1]\n- Zeitachse 6. Dezember 2026: Wiedereintritt [S1]\n"
                         "Laut Bericht sagte die Agentur: „Die Bahn ließ sich nicht genau vorhersagen.“ [S2]\n"
                         "- Darstellung Leitmedien: sachlich, Fokus auf Technik (Ton: neutral) [S1]\n"
                         "- Darstellung Boulevard: Fokus auf Gefahr (Ton: alarmierend) [S2]\n"
                         "Werte 2022: 5 km, 2023: 8 km, 2024: 10 km, 2025: 20 km. Im Landtag hat Partei A 39 von 83 Sitzen, nötig sind 42. In Dänemark."}

BEATS = [
    {"part": "seg0", "at": "1,8 Tonnen", "block": "number", "value": "1,8 Tonnen", "label": "Masse", "refs": ["S1"]},
    {"part": "seg0", "at": "Am 6. Dezember", "block": "timeline", "items": [{"label": "6. Dezember 2026", "text": "Wiedereintritt"},
                                                                               {"label": "2024", "text": "Bahn verfolgt"}], "refs": ["S1"]},
    {"part": "seg1", "at": "Der Ort", "block": "quote", "text": "Die Bahn ließ sich nicht genau vorhersagen.", "by": "Agentur", "refs": ["S2"]},
    {"part": "seg1", "at": "vorhersagen", "block": "line", "items": [{"label": "2022", "value": 5}, {"label": "2023", "value": 8},
                                                                    {"label": "2024", "value": 10}, {"label": "2025", "value": 20}], "refs": ["S1"]},
    {"part": "seg2", "at": "Die Bahn", "block": "parliament", "items": [{"label": "Partei A", "value": 39}], "total": 83, "needed": 42, "refs": ["S1"]},
    {"part": "seg2", "at": "verfolgt", "block": "bubbles", "items": [{"label": "Leitmedien", "text": "Fokus auf Technik"},
                                                                     {"label": "Boulevard", "text": "Fokus auf Gefahr"}], "refs": ["S1", "S2"]},
    {"part": "outro", "at": "Offen ist", "block": "map", "region": "Dänemark", "refs": ["S1"]},
    # ungültig:
    {"part": "seg0", "at": "Er wog", "block": "number", "value": "99", "label": "erfunden", "refs": ["S1"]},
    {"part": "seg1", "at": "Der Ort", "block": "quote", "text": "Das hat niemand gesagt, wirklich niemand.", "by": "X", "refs": ["S2"]},
    {"part": "seg2", "at": "nirgends", "block": "kinetic", "text": "Die Bahn"},
    {"part": "hook", "at": "Ein", "block": "map", "region": "Atlantis", "refs": ["S1"]},
    {"part": "seg0", "at": "Er", "block": "kinetic", "text": "frei erfunden"},
]


def test_validate_keeps_grounded_and_drops_invented():
    ok, dropped = SB.validate(R, BEATS, "chat")
    assert [b["block"] for b in ok] == ["number", "timeline", "quote", "line", "parliament", "bubbles", "map"]
    reasons = {d["reason"] for d in dropped}
    assert "Zahl nicht im Material" in reasons and "Zitat nicht wörtlich im Material" in reasons
    assert "Ankerwort nicht im gesprochenen Text" in reasons and "Region unbekannt" in reasons
    assert "Text nicht wörtlich aus dem Abschnitt" in reasons
    assert all("word" in b for b in ok)


def test_statements_for_check():
    ok, _ = SB.validate(R, BEATS, "chat")
    from app.creator.check import statements

    st = statements({**R, "storyboard": {"beats": ok}})
    beats = [s for s in st if s[0] == "beats"]
    assert {ok[i]["block"] for _a, i, _s in beats} == {"timeline", "bubbles"}


def test_geo_lookup():
    assert geo.find("USA") == ("country", "Vereinigte Staaten")
    assert geo.find("NRW") == ("state", "Nordrhein-Westfalen")
    assert geo.shape("Sachsen-Anhalt")["kind"] == "state"


def test_story_mode_renders_all_formats():
    ok, _ = SB.validate(R, BEATS, "chat")
    r = {**R, "storyboard": {"beats": ok}}
    for fmt in V.FORMATS:
        vid = V.preview_video(r, cards.Profile(), fmt, story=True)
        kinds = [sc.kind for sc in vid.scenes]
        assert "beat" in kinds and kinds[0] == "cover" and kinds[-1] == "end"
        assert all(a.end == b.start for a, b in zip(vid.scenes, vid.scenes[1:], strict=False))
        for n in range(len(vid.scenes)):
            assert V.scene_png(vid, n, 160)[:4] == b"\x89PNG"
        import skia

        surf = skia.Surface(vid.W, vid.H)
        for sc in vid.scenes[1:]:  # mitten im Übergang
            vid.frame(surf.getCanvas(), sc.start + 0.2)
    assert V.content_hash(r, cards.Profile(), None, 1.0, "9x16", True) != V.content_hash(r, cards.Profile(), None, 1.0, "9x16", False)

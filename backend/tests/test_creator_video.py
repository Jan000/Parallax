"""Animiertes Video: Zeitplan, Szenen, Zahlen und ein Einzelbild (ohne Stimme, ohne ffmpeg)."""
from app.creator import cards
from app.creator import video as V
from app.creator import voice as Vo

RESULT = {
    "title": "Satellit kehrt unkontrolliert zurück",
    "hook": "Ein alter Satellit ist zur Erde zurückgekehrt.",
    "segments": [
        {"text": "Er wog laut Bericht 1,8 Tonnen. Am 6. Dezember trat er wieder ein.", "refs": ["S1"], "card": 1},
        {"text": "Der Ort ließ sich z. B. nicht vorhersagen.", "refs": ["S2"], "card": None},
        {"text": "Die Bahn wurde laut Katalog verfolgt.", "refs": ["S1", "S2"]},
    ],
    "outro": "Offen ist, ob Teile den Boden erreichten.",
    "cards": [
        {"text": "Der Satellit wog 1,8 Tonnen.", "status": "belegt", "refs": ["S1"], "big": "1,8 Tonnen", "bars": []},
        {"text": "Bahn verfolgt", "status": "umstritten", "by": "Agentur", "refs": ["S2"], "big": "",
         "bars": [{"label": "2024", "value": 10, "shown": "10 km"}, {"label": "2025", "value": 20, "shown": "20 km"}]},
    ],
    "open_points": ["Ob Trümmer den Boden erreichten"],
    "sources": {"S1": {"name": "celestrak.org", "date": "2026-12-06"}, "S2": {"name": "kreisbote.de", "date": "2026-12-07"}},
    "stand": "2026-12-07T10:00:00+00:00",
    "verdict": {"claim": "(Herkunft laut Nutzer: https://x.example/a)\n„Satellit stürzt ab.“", "rating": "stimmt größtenteils", "summary": "Kurz."},
}


def test_split_sentences_keeps_ordinals_and_abbrev():
    s = Vo.split_sentences("Am 6. Dezember trat er ein. Das sagt z. B. Dr. Meier. Danach: Ruhe!")
    assert s == ["Am 6. Dezember trat er ein.", "Das sagt z. B. Dr. Meier.", "Danach: Ruhe!"]
    assert not Vo.sentence_end("6.", "am")
    assert Vo.sentence_end("ein.", "trat er")


def test_card_assignment_by_shared_sources():
    # Karte 2 hat kein Segment → Segment ohne Karte mit gemeinsamer Quelle (S2), das erste davon
    assert Vo.card_for_segments(RESULT) == [1, 2, None]


def test_estimated_timing_without_voice():
    parts, pcm, total = Vo.synthesize(RESULT, None)
    assert pcm is None and [p.key for p in parts] == ["hook", "seg0", "seg1", "seg2", "outro"]
    assert all(p.words and p.words[0].start >= p.start - 1e-6 and p.words[-1].end <= p.end + 1e-6 for p in parts)
    assert total > parts[-1].end


def test_word_times_follow_phoneme_spans():
    spans = [(i * 0.1, i * 0.1 + 0.1) for i in range(10)]
    ws = Vo._word_times(["a", "–", "b"], [5, 0, 5], spans, 1.0, 1.0)
    assert ws[0].start == 1.0 and abs(ws[0].end - 1.5) < 1e-9 and ws[1].start == ws[1].end and abs(ws[2].end - 2.0) < 1e-9


def test_numbers_and_claim():
    assert V.count_parts("1,8 Tonnen") == ("", 1.8, 1, False, " Tonnen")
    assert V.count_parts("42 von 83")[1] == 42
    assert V.count_parts("2025") is None  # Jahreszahlen zählen nicht hoch
    assert V.fmt_num(11334, 0, True) == "11.334" and V.fmt_num(1.25, 1, False) == "1,2"
    assert V.claim_text(RESULT["verdict"]["claim"]) == "Satellit stürzt ab."


def test_scenes_and_frame():
    parts, _, total = Vo.synthesize(RESULT, None)
    vid = V.Video(RESULT, cards.Profile(handle="@test"), parts, total)
    kinds = [sc.kind for sc in vid.scenes]
    assert kinds == ["cover", "fact", "fact", "verdict", "end"]  # Urteil beim ersten Segment ohne Karte
    assert vid.scenes[0].start == 0 and vid.scenes[-1].end == vid.duration
    assert all(a.end == b.start for a, b in zip(vid.scenes, vid.scenes[1:], strict=False))
    png = V.poster(RESULT, cards.Profile(), t=vid.scenes[1].start + 1.0)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_content_hash_changes_with_text_and_voice():
    p = cards.Profile()
    h = V.content_hash(RESULT, p, "thorsten", 1.0)
    assert h == V.content_hash(dict(RESULT), p, "thorsten", 1.0)
    assert h != V.content_hash({**RESULT, "hook": "Anders."}, p, "thorsten", 1.0)
    assert h != V.content_hash(RESULT, p, None, 1.0)


def test_all_formats_render_every_scene():
    for fmt in V.FORMATS:
        vid = V.preview_video(RESULT, cards.Profile(), fmt)
        assert (vid.W, vid.H) == (V.FORMATS[fmt].w, V.FORMATS[fmt].h)
        for n in range(len(vid.scenes)):
            assert V.scene_png(vid, n, 200)[:4] == b"\x89PNG"
        assert [s["kind"] for s in V.scene_list(vid)] == [sc.kind for sc in vid.scenes]


def test_cues_have_no_single_word_orphans():
    words = [Vo.Word(w, i * 0.3, i * 0.3 + 0.25) for i, w in enumerate(
        ("Starke Anpassung an Männlichkeitsnormen hängt mit schlechterer psychischer Gesundheit und geringerer "
         "Hilfesuche zusammen, sagt die Studie.").split())]
    part = Vo.Part("seg0", "", None, 0, words[-1].end, words)
    cues = V.build_cues(V.Fonts(), [part], "bold", 54, V.FORMATS["9x16"].cw, 2)["seg0"]
    assert all(len(c.words) >= 3 for c in cues)
    assert sum(len(c.words) for c in cues) == len(words)
    assert all(sum(len(ln) for ln in c.lines) == len(c.words) for c in cues)


def test_text_helpers():
    assert V.nb("69,2 % der Fälle") == "69,2 % der Fälle"
    assert V.complete_sentences("Erster Satz. Zweiter ist abgeschnit") == "Erster Satz."
    assert V.complete_sentences("Nur ein Rest ohne Punkt") == "Nur ein Rest ohne Punkt"
    f = V.Fonts().get("regular", 30)
    lines = V.name_list(f, ["Quelle Nummer %d" % i for i in range(30)], 600, 2)
    assert len(lines) <= 2 and lines[-1].endswith("u. a.")


def test_manual_card_assignment_is_kept():
    assert Vo.card_for_segments({**RESULT, "video_cards_manual": True}) == [1, None, None]


def test_deck_cleans_verdict_and_never_shows_caveat():
    from app.creator import generate as G

    r = {**RESULT, "open_points": [], "caveat": "Nicht als Tatsache darstellen: X",
         "verdict": {"claim": "„Zitat“", "rating": "falsch", "summary": "Ganz. Abgeschnit"}}
    d = G.deck(r)
    v = next(s for s in d if s["type"] == "verdict")
    assert v["claim"] == "Zitat" and v["summary"] == "Ganz."
    end = d[-1]
    assert end["points"] == [] and "Nicht als Tatsache" not in end["alt"] and end["sources"]
    assert cards.render_slide(end, "9x16", cards.Profile(), "T", len(d), len(d), None)[:4] == b"\x89PNG"

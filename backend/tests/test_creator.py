from app.creator import cards
from app.creator.generate import Material, description, script_text


def test_description_and_script():
    m = Material()
    s1 = m.src("a1", "tagesschau.de", "Titel A", "https://t.de/a", None)
    out = {"hook": "Was stimmt?", "segments": [{"text": "Satz eins.", "refs": [s1]}, {"text": "Überleitung.", "refs": []}],
           "outro": "Quellen unten.", "cards": [{"text": "x", "status": "belegt", "refs": [s1]}], "hashtags": ["Mindestlohn", "#Politik"]}
    d = description(out, m.sources)
    assert "Quellen:\n• tagesschau.de: Titel A https://t.de/a" in d and d.endswith("#Mindestlohn #Politik")
    assert script_text(out, True, m.sources).splitlines()[2] == "Satz eins. [tagesschau.de]"


def test_card_png():
    png = cards.render("Der Mindestlohn steigt 2027 auf 14,60 Euro pro Stunde.", "belegt", "", ["tagesschau.de, 05.12.2026"], "Mindestlohn", 1, 3)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10000


def test_clean_url():
    from app.creator.generate import clean_url

    assert clean_url("https://dw.com/a?maca=de-rss&x=1") == "https://dw.com/a?x=1"
    assert clean_url("https://youtube.com/watch?v=abc&utm_source=x") == "https://youtube.com/watch?v=abc"
    assert clean_url("https://t.de/a") == "https://t.de/a"


def test_charts_png():
    from app.creator import charts

    b = charts.bars("Titel", "Untertitel", [("Öffentlich-rechtlich", "#4a7ab0", 7, "7 Quellen"), ("International", "#3a3", 0, "keine")], "Fuß")
    tl = charts.timeline("Thema", "Zeitachse", [("06.09.2026", "Landtagswahl"), ("08.12.2026", "Wahl des Ministerpräsidenten im Landtag")], "Fuß")
    assert b[:4] == b"\x89PNG" and tl[:4] == b"\x89PNG"


def test_fact_and_attribution_status():
    from app.creator.generate import attribution_status, fact_status

    assert fact_status({"verdict": "belegt"}, True) == "belegt"
    assert fact_status({"verdict": "teilweise", "note": "Zahl gerundet"}, True).endswith("Prüfhinweis: Zahl gerundet")
    for v in ("nicht_belegt", "widerspricht", "zitat_fehlt", "ohne_quelle"):
        assert fact_status({"verdict": v}, True).startswith("NICHT belegt")
    assert fact_status(None, True).startswith("NICHT belegt")  # Prüfung lief, Eintrag fehlt
    assert fact_status(None, False).startswith("ungeprüft")
    assert attribution_status({"verdict": "belegt"}, True) == ""
    assert "NICHT belegt" in attribution_status({"verdict": "zitat_fehlt"}, True)
    assert attribution_status(None, False) == ""


def test_parse_verdict():
    from app.creator.generate import parse_verdict

    ans = "**Einordnung: irreführend**\n\nDie Zahl stimmt, aber [laut Destatis](https://x.de) nur für 2023.\n\n### Teilaussagen\n- …"
    assert parse_verdict(ans) == ("irreführend", "Die Zahl stimmt, aber laut Destatis nur für 2023.")
    assert parse_verdict("ohne Format") is None


def test_check_statements_and_routes():
    from app.creator.check import split_routes, statements, summary

    r = {"segments": [{"text": "Überleitung", "refs": []}, {"text": "A", "refs": ["S1"]}, {"text": "B", "refs": ["S1", "S2"]}],
         "cards": [{"text": "K", "status": "belegt", "refs": ["S1"]}, {"text": "U", "status": "unklar", "refs": ["S1"]},
                   {"text": "M", "status": "meinung", "by": "X", "refs": ["S1"]}]}
    st = statements(r)
    assert [(a, i) for a, i, _ in st] == [("segments", 1), ("segments", 2), ("cards", 0), ("cards", 2)]
    assert st[3][2]["by"] == "X"
    art, chat = split_routes(st, {"S1": {"article_id": 5}, "S2": {"url": "https://x"}})
    assert [(a, i) for a, i, _ in art] == [("segments", 1), ("cards", 0), ("cards", 2)] and [(a, i) for a, i, _ in chat] == [("segments", 2)]
    assert summary({"segments": [None, {"verdict": "belegt"}, {"verdict": "teilweise"}], "cards": []}) == {"belegt": 1, "teilweise": 1, "checked": 2, "problems": 1}


def test_length_control():
    from app.creator.generate import shorten_prompts, too_long

    out = {"hook": "eins zwei", "segments": [{"text": " ".join(["wort"] * 170), "refs": ["S1"]}], "outro": "ende"}
    assert too_long(out, 60) and not too_long(out, 90)
    system, user = shorten_prompts(out, 60)
    assert "144 Wörter" in system and '"refs"' in user


def test_deck_and_slides():
    from app.creator.generate import deck

    r = {"title": "Wahl in Sachsen-Anhalt", "hook": "Was ist belegt?", "stand": "2026-12-07T10:00:00+00:00",
         "sources": {"S1": {"name": "MDR", "date": "2026-12-06"}},
         "segments": [{"text": "x", "refs": ["S1"]}],
         "cards": [{"text": "Der Landtag hat 83 Sitze; für die Mehrheit braucht es 42 Stimmen.", "status": "belegt", "refs": ["S1"], "big": "42 von 83",
                    "bars": [{"label": "AfD", "value": 39, "shown": "39 Sitze"}, {"label": "CDU", "value": 22, "shown": "22 Sitze"}]},
                   {"text": "Die Wahl sei ein Signal.", "status": "meinung", "by": "Sepp Müller (CDU)", "refs": ["S1"]}],
         "open_points": ["Ob ein zweiter Wahlgang nötig wird."], "verdict": {"claim": "Die AfD hat die Mehrheit.", "rating": "falsch", "summary": "39 von 83."}}
    d = deck(r)
    assert [s["type"] for s in d] == ["cover", "verdict", "fact", "fact", "end"]
    assert d[2]["sources"] == ["MDR, 06.12.2026"] and "Stand: 07.12.2026" in d[2]["alt"] and "AfD: 39 Sitze" in d[2]["alt"]
    assert d[2]["card"] == 0 and d[3]["card"] == 1
    for fmt in ("9x16", "4x5", "overlay"):
        for n, sl in enumerate(d, 1):
            png = cards.render_slide(sl, fmt, cards.Profile(handle="parallax", accent=cards.hex_rgb("#3366CC")), r["title"], n, len(d), "07.12.2026")
            assert png[:4] == b"\x89PNG"
    assert cards.hex_rgb("zzz") == (224, 162, 58)


def test_plan_srt_platforms():
    from app.creator.generate import plan, platform_texts, refresh, srt

    out = {"hook": "Was stimmt an der Zahl?", "outro": "Quellen unten.", "stand": "2026-12-07T10:00:00+00:00", "hashtags": ["Landtag"],
           "segments": [{"text": "Der Landtag hat 83 Sitze. Für die Mehrheit braucht es 42 Stimmen im ersten Wahlgang, sonst folgt ein zweiter.", "refs": ["S1"], "card": 1},
                        {"text": "Überleitung.", "refs": [], "card": 7}],
           "cards": [{"text": "x", "status": "belegt", "refs": ["S1"]}],
           "sources": {"S1": {"name": "MDR", "title": "Wahl", "url": "https://mdr.de/a?utm_source=x", "date": "2026-12-06"}}}
    p = plan(out)
    assert [r["part"] for r in p] == ["hook", "seg0", "seg1", "outro"] and p[1]["card"] == 1 and p[2]["card"] is None
    assert p[0]["start"] == 0 and p[-1]["end"] > p[1]["end"]
    s = srt(out)
    assert s.startswith("1\n00:00:00,000 --> ") and all(len(line) <= 42 for line in s.splitlines())
    pt = platform_texts(out, out["sources"])
    assert "https" not in pt["tiktok"] and "MDR (06.12.2026): „Wahl“" in pt["instagram"] and "https://mdr.de/a" in pt["youtube"] and "utm_" not in pt["youtube"]
    assert "Stand 07.12.2026" in pt["pinned"] and len(pt["pinned"]) < 200
    r = refresh(dict(out))
    assert r["words"] > 10 and r["plan"] and r["platforms"]["tiktok"]


def test_revise_prompts_and_apply():
    from app.creator.generate import RevisedPart, ScriptOut, Segment, apply_revision, revise_prompts

    r = {"material": "Material…", "hook": "H", "outro": "O", "sources": {"S1": {}, "S2": {}},
         "segments": [{"text": "A", "refs": ["S1"], "card": 1}, {"text": "B", "refs": ["S2"], "card": None}]}
    system, user, schema = revise_prompts(r, "seg:1", "gegenposition")
    assert schema is RevisedPart and "Segment 2" in user and "Gegenposition" in system
    out = apply_revision(r, "seg:1", RevisedPart(text="B neu", refs=["S1", "S9"]))
    assert out["segments"][1] == {"text": "B neu", "refs": ["S1"], "card": None} and r["segments"][1]["text"] == "B"
    out = apply_revision(r, "hook", RevisedPart(text="H2"))
    assert out["hook"] == "H2"
    _s, _u, schema = revise_prompts(r, "all", "kuerzer")
    assert schema is ScriptOut
    out = apply_revision(r, "all", ScriptOut(hook="h", outro="o", segments=[Segment(text="x", refs=["S2", "S7"])]))
    assert out["segments"] == [{"text": "x", "refs": ["S2"], "card": 1}]  # Kartenzuordnung bleibt


def test_video_statements():
    from app.creator.update import video_statements

    txt = video_statements({"segments": [{"text": "A"}], "cards": [{"status": "belegt", "text": "K", "big": "42"}]})
    assert txt == "- A\n- Karte (belegt): 42 K"


def test_check_includes_own_segments_without_refs():
    from app.creator.check import split_routes, statements

    r = {"segments": [{"text": "Eigener Satz ohne Quelle", "refs": [], "own": True}, {"text": "Mit Artikel", "refs": ["S1"]}, {"text": "  ", "refs": [], "own": True},
                      {"text": "Überleitung", "refs": []}],
         "cards": [], "sources": {"S1": {"article_id": 5}}}
    st = statements(r)
    assert [x[1] for x in st] == [0, 1]
    art, chat = split_routes(st, r["sources"])
    assert [x[1] for x in art] == [1] and [x[1] for x in chat] == [0]


def test_ground_prompt_and_slim_source():
    from app.creator.check import _slim
    from app.creator.generate import ground_prompt

    r = {"segments": [{"text": "Beim Suizid ist die Datenlage dünner.", "refs": ["S5"]}],
         "check": {"segments": [{"verdict": "teilweise", "note": "Datenlage fehlt"}]},
         "sources": {"S5": {"name": "destatis.de", "url": "https://destatis.de/x"}, "S6": {"name": "doi.org", "url": "https://doi.org/1"}}}
    u = ground_prompt(r, 0, [("[S6] Lese Studie", "13 Studien schwach")])
    assert "S6: doi.org" in u and "[S6] Lese Studie" in u and "teilweise – Datenlage fehlt" in u
    assert _slim({"verdict": "belegt", "source": "[S6] Lese Studie"})["source"] == "S6"
    assert "source" not in _slim({"verdict": "belegt", "source": "Webseite: x"})


def test_focus_json_result_finds_late_passage():
    from app.verify.claims import focus

    txt = '{"id": "W1", "text": "' + "Einleitung ohne Bezug. " * 400 + 'Quality: one strong, four moderate and 13 weak studies (EPHPP)." }'
    out = focus(txt, ["13 von 18 Studien waren nach EPHPP schwach"], 1500)
    assert "13 weak" in out and out.startswith('{"id"')

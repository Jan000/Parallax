from app.verify.evidence import build_prompt, norm, quote_in, statements, summarize, wording_found


def test_quote_matching_normalizes():
    text = "Der Kanzler sagte: „Wir werden die Steuern nicht erhöhen.“ Später ergänzte er – sinngemäß – weitere Punkte."
    assert quote_in("Wir werden die Steuern nicht erhöhen", text)
    assert quote_in("„wir werden die steuern nicht erhöhen.“", text)
    assert quote_in("Der Kanzler sagte … nicht erhöhen", text)  # Auslassung
    assert not quote_in("Wir werden die Steuern senken", text)
    assert not quote_in("Der", text)  # zu kurz
    assert norm("A  -  B") == "a - b"


def test_wording_and_statements():
    assert wording_found(["„Asylchaos“", "Brandmauer"], ["Das Asylchaos geht weiter."]) == [True, False]
    result = {"facts": [{"text": "X", "article_ids": [1]}, {"text": "Y", "article_ids": []}], "timeline": [{"date": "1.1.", "event": "E", "article_ids": [2]}]}
    st = statements(result)
    assert [(s, i) for s, i, _ in st] == [("facts", 0), ("timeline", 0)]
    user, qmap = build_prompt(st, {1: ("Q-Name", "Text eins"), 2: ("Andere", "Text zwei")})
    assert "[Q1] Q-Name" in user and "S1 [Fakt; Quellen: Q1] X" in user and "S2 [Zeitachse; Quellen: Q2] 1.1.: E" in user
    assert qmap == {"Q1": 1, "Q2": 2}
    s = summarize({"facts": [{"verdict": "belegt"}, {"verdict": "zitat_fehlt"}]}, [[True, False]])
    assert s["belegt"] == 1 and s["zitat_fehlt"] == 1 and s["wording_found"] == 1 and s["wording_total"] == 2


def test_quote_fuzzy_inflection():
    from app.verify.evidence import quote_fuzzy

    text = "Die vom Landesverfassungsschutz als gesichert rechtsextremistisch eingestufte AfD in Sachsen-Anhalt verfügt über 39 Sitze."
    assert quote_fuzzy("vom Landesverfassungsschutz als gesichert rechtsextremistisch eingestuften AfD in Sachsen-Anhalt", text) >= 0.9
    assert quote_fuzzy("vom Bundesamt als harmlos und demokratisch eingestufte Partei in Bayern", text) < 0.9


def test_study_mentions():
    from app.research.cited import mentions

    arts = [(1, "Q", "Kurz. Laut einer Studie des IW Köln verdienen Beschäftigte im Osten zehn Prozent weniger als im Westen. Das Wetter war schön und sonnig heute im ganzen Land."),
            (2, "R", "Forscher der Universität Mannheim haben in einer Umfrage 2.000 Menschen befragt und Erstaunliches festgestellt.")]
    m = mentions(arts)
    assert [x[0] for x in m] == ["M1", "M2"] and m[0][1] == 1 and "IW Köln" in m[0][3]


def test_actor_quotes():
    from app.research.actors import extract_quotes

    t = ("„Wir werden die Wahl gewinnen und regieren“, sagte Siegmund am Abend. Später erklärte Ulrich Siegmund: „Die CDU muss sich entscheiden, mit wem sie arbeitet.“ "
         "„Das ist ein ganz anderes Zitat von jemand anderem“, sagte Schulze.")
    q = extract_quotes("Ulrich Siegmund", t)
    assert q == ["Wir werden die Wahl gewinnen und regieren", "Die CDU muss sich entscheiden, mit wem sie arbeitet."]


def test_contradiction_with_hedging_note_becomes_partial():
    from app.verify.evidence import Check, _apply

    text = "Die Kritik ist überzogen und selbstgerecht. Die etablierten Parteien sollten das BSW inhaltlich stellen."
    chunk = [("opinions", 0, {"article_ids": [711]})]
    items = {"opinions": [None]}
    c = Check(id="S1", source="Q1", quote="Die Kritik ist überzogen und selbstgerecht.", verdict="widerspricht",
              note="Zwar hält FAZ die Kritik für überzogen, die Zuschreibung ist ungenau. Teilweise stimmig.")
    _apply(chunk, [c], {"Q1": 711}, {711: ("FAZ.NET", text)}, items)
    assert items["opinions"][0]["verdict"] == "teilweise"
    c2 = c.model_copy(update={"note": "Die Quelle nennt 12 statt 39 Sitze."})
    _apply(chunk, [c2], {"Q1": 711}, {711: ("FAZ.NET", text)}, items)
    assert items["opinions"][0]["verdict"] == "widerspricht"


def test_verification_aggregate():
    from datetime import UTC, datetime

    from app.verify.evidence import aggregate

    v1 = {"items": {"facts": [{"verdict": "belegt"}, {"verdict": "belegt"}, {"verdict": "ohne_quelle"}],
                    "opinions": [{"verdict": "teilweise"}, {"verdict": "belegt"}]}}
    v2 = {"items": {"facts": [{"verdict": "widerspricht"}]}}
    r = aggregate([("story", "claude-sonnet-5-5", datetime(2026, 12, 6, tzinfo=UTC), v1),
                   ("topic", "claude-opus-5-5", datetime(2026, 11, 20, tzinfo=UTC), v2)])
    assert r["analyses"] == 2 and r["checked"] == 5 and r["belegt"] == 3 and r["rate"] == 0.6
    assert r["by_section"]["opinions"]["teilweise"] == 1 and r["by_section"]["facts"]["rate"] == round(2 / 3, 3)
    assert [w["week"] for w in r["by_week"]] == ["2026-W47", "2026-W49"]
    assert r["by_model"][0]["analyses"] == 1


def test_prompt_has_publication_date():
    from datetime import datetime

    from app.verify.evidence import build_prompt

    stmts = [("timeline", 0, {"article_ids": [5], "date": "04.12.2026", "event": "Ankunft"})]
    user, _ = build_prompt(stmts, {5: ("ORF.at", "Gestern kam sie an.")}, {5: datetime(2026, 12, 5, 9, 0)})
    assert "veröffentlicht Samstag, 05.12.2026" in user

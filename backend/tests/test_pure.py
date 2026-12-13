from datetime import UTC, datetime

from app.cluster.clusterer import Candidate, choose_story, jaccard
from app.ingest.feeds import canonical_url, clean_text, parse_entries
from app.nlp.enrich import hamming, simhash
from app.scoring.scorer import blindspot, bubble_coverage, relevance


def test_canonical_url_strips_tracking():
    assert canonical_url("HTTPS://WWW.Spiegel.de/politik/a-1/?utm_source=rss&id=5#top") == "https://www.spiegel.de/politik/a-1?id=5"


def test_clean_text():
    assert clean_text("<p>Hallo&nbsp;<b>Welt</b></p>") == "Hallo Welt"
    assert clean_text(None) is None


def test_parse_entries_rss():
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
    <item><title>Eins</title><link>https://x.de/1?utm_medium=rss</link><description>&lt;p&gt;Lead&lt;/p&gt;</description>
    <pubDate>Sat, 05 Dec 2026 10:00:00 GMT</pubDate></item>
    <item><title>Ohne Link</title></item></channel></rss>"""
    out = parse_entries(xml, datetime(2026, 12, 6, tzinfo=UTC))
    assert len(out) == 1
    assert out[0]["url"] == "https://x.de/1" and out[0]["lead"] == "Lead" and out[0]["feed_rank"] == 0


def test_simhash_near_duplicates():
    a = simhash("Bundestag beschließt neues Heizungsgesetz nach langer Debatte im Parlament")
    b = simhash("Bundestag beschließt neues Heizungsgesetz nach langer Debatte im Parlament.")
    c = simhash("Erdbeben erschüttert Japan, Tsunami-Warnung für die Küste ausgegeben")
    assert hamming(a, b) <= 3 < hamming(a, c)


def test_cluster_support():
    from datetime import UTC, datetime, timedelta

    assert jaccard(["a", "b"], ["b", "c"]) == 1 / 3
    now = datetime(2026, 12, 12, 12, tzinfo=UTC)
    fresh = now - timedelta(hours=6)
    # zwei starke Nachbarn → Rückhalt reicht; ein einzelner Brückenartikel in einer großen Story nicht
    assert choose_story([Candidate(1, [0.95, 0.93, 0.85], 20, fresh)], now) == 1
    assert choose_story([Candidate(1, [0.95, 0.86, 0.85], 20, fresh)], now) is None
    # Einzelartikel-Story: ein starker Nachbar genügt
    assert choose_story([Candidate(2, [0.925], 1, fresh)], now) == 2
    # mehr Rückhalt gewinnt vor höherer Einzelähnlichkeit
    assert choose_story([Candidate(1, [0.97, 0.80], 9, fresh), Candidate(3, [0.93, 0.93, 0.93], 9, fresh)], now) == 3
    # wortgleiche Agenturmeldung zählt als Rückhalt, aber nur in den ersten 24 h
    assert choose_story([Candidate(4, [0.90], 30, fresh, title_hit=True)], now) == 4
    assert choose_story([Candidate(4, [0.90], 30, now - timedelta(days=2), title_hit=True)], now) is None
    # Story läuft seit 4 Tagen: nötige Ähnlichkeit 0,92 + 0,12
    assert choose_story([Candidate(5, [0.95, 0.95], 50, now - timedelta(days=4))], now) is None


def test_coverage_and_blindspot():
    active = {1: 5, 2: 5, 3: 4, 4: 3}
    cov = bubble_coverage({1: {10, 11}, 2: {20}}, active)
    assert cov[1] == 1.0 and cov[2] == 0.5 and cov[3] == 0.0
    sides = {1: "left", 2: "none", 3: "right", 4: "right"}
    assert blindspot(cov, sides, source_count=3) == (0.0, None)  # zu wenige Quellen
    score, missing = blindspot(cov, sides, source_count=6)
    assert score > 0 and missing == "right"
    # beide Seiten berichten -> kein Blindspot, auch wenn neutrale Bubbles fehlen
    assert blindspot({1: 1.0, 2: 0.0, 3: 0.6, 4: 0.0}, sides, source_count=10) == (0.0, None)
    # nur neutrale Bubble berichtet -> kein Blindspot
    assert blindspot({1: 0.0, 2: 1.0, 3: 0.0, 4: 0.0}, sides, source_count=10) == (0.0, None)
    # Grenzfall-Quelle mit Bezug zur rechten Seite berichtet → rechte Seite fehlt nicht ganz
    assert blindspot(cov, sides, source_count=6, partial={4}) == (0.0, None)
    assert blindspot(cov, sides, source_count=6, partial={2})[1] == "right"


def test_entity_casing():
    from app.nlp.enrich import normalize_entity

    assert normalize_entity("„AfD“") == "AfD"
    assert normalize_entity("dpa") is None
    assert jaccard(["AfD", "CDU"], ["afd"]) == 0.5


def test_relevance_decays():
    assert relevance(10, 1.0, 0) > relevance(10, 1.0, 24) > 0
    assert relevance(10, 1.0, 0) > relevance(10, 0.2, 0)


# ---------- Zeitplan automatischer Analysen ----------
def test_schedule_due_and_spread():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.llm import schedule

    tz = ZoneInfo("Europe/Berlin")
    at = lambda h, m: datetime(2026, 12, 6, h, m, tzinfo=tz)  # noqa: E731
    # vor dem Fenster nichts fällig, im Takt fällig, gleicher Takt nicht doppelt
    assert schedule.due_slot(at(5, 0), 6, 23, 60, None) is None
    assert schedule.due_slot(at(6, 3), 6, 23, 60, None) == at(6, 0)
    assert schedule.due_slot(at(6, 5), 6, 23, 60, at(6, 0)) is None
    assert schedule.due_slot(at(6, 30), 6, 23, 60, None) is None
    assert schedule.due_slot(at(23, 0), 6, 23, 60, None) is None  # Ende exklusiv
    # 17 Läufe 6–22 Uhr; um 20:00 noch 3 (20, 21, 22)
    assert schedule.runs_left(at(5, 0), 6, 23, 60) == 17
    assert schedule.runs_left(at(20, 0), 6, 23, 60) == 3
    # 20 Analysen auf 17 Läufe → 2 pro Lauf (max 3); am Abend Rest nachholen, aber höchstens max_per_run
    assert schedule.per_run_limit(20, 17, 3) == 2
    assert schedule.per_run_limit(10, 3, 3) == 3
    assert schedule.per_run_limit(0, 5, 3) == 0
    assert schedule.next_run(at(23, 30), 6, 23, 60, at(22, 0)) == datetime(2026, 12, 7, 6, 0, tzinfo=tz)


def test_report_schedule():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.llm import schedule

    tz = ZoneInfo("Europe/Berlin")
    at = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=tz)  # noqa: E731
    assert schedule.report_due(at(6, 7, 2), 7, 24, None)
    assert not schedule.report_due(at(6, 8), 7, 24, None)
    assert not schedule.report_due(at(6, 7, 15), 7, 24, None)  # außerhalb des Tick-Fensters
    assert not schedule.report_due(at(7, 7), 7, 24, at(7, 7, 1))  # schon gelaufen
    assert schedule.report_due(at(7, 7), 7, 24, at(6, 7, 1))
    assert schedule.report_due(at(6, 19), 7, 12, at(6, 7))  # 12-h-Takt: 7 und 19 Uhr
    assert not schedule.report_due(at(7, 7), 7, 168, at(6, 7))  # wöchentlich
    assert schedule.next_report(at(6, 8), 7, 24, at(6, 7)) == at(7, 7)
    assert schedule.next_report(at(6, 8), 7, 168, at(6, 7)) == at(13, 7)


def test_partial_json_scan_and_salvage():
    from app.llm.progress import salvage_json, scan_partial

    txt = '{"title": "Lage in der Ukraine", "overview": "Kurz.", "facts": [{"text": "A", "refs": ["A1"]}, {"text": "B", "re'
    key, counts, headline = scan_partial(txt)
    assert key == "facts" and counts == {"facts": 2} and headline == "Lage in der Ukraine"
    d = salvage_json(txt)
    assert d == {"title": "Lage in der Ukraine", "overview": "Kurz.", "facts": [{"text": "A", "refs": ["A1"]}]}
    # Strings mit Klammern/Kommas/Escapes stören nicht
    txt2 = '{"title": "a, [b] {c} \\"d\\"", "open_questions": ["x?", "y'
    assert scan_partial(txt2)[1] == {"open_questions": 1}
    assert salvage_json(txt2) == {"title": 'a, [b] {c} "d"', "open_questions": ["x?"]}
    assert salvage_json("") is None and salvage_json('{"ti') is None


def test_clean_media_lead():
    from app.nlp.enrich import clean_media_lead

    d = ("HAMBURG: Öffentliche Toilette wird zum Millionen-Desaster! Ob Geld zurückfließt, ist offen. #weltnachrichtensender #hamburg "
         "🔔 Abonniere unseren WELT-TV News-Channel! https://www.youtube.com/WELTVideoTV Unsere YouTube-Kanäle: …")
    assert clean_media_lead(d) == "HAMBURG: Öffentliche Toilette wird zum Millionen-Desaster! Ob Geld zurückfließt, ist offen."
    # beginnt mit Werbung: nur Links/Hashtags entfernen, Rest bleibt
    assert "Interview" in clean_media_lead("👉 https://x.y/abc #tag Interview mit der Ministerin über den Haushalt")

"""Datenqualität: Boilerplate, Consent-Erkennung, JSON-LD, Feed-Volltext, Merge-Regel, Suche, Belegprüfung im Chat."""
from types import SimpleNamespace

from app.cluster.clusterer import merge_decision
from app.ingest.boilerplate import candidate_lines, clean_body, is_consent_page, line_hash, norm_line
from app.ingest.extract import Fetched, finish, jsonld_body
from app.ingest.feeds import feed_body, html_text, rewrite_link


# ---------------------------------------------------------------- Boilerplate
def test_global_patterns_removed():
    body = (
        "Dieser Ausdruck wurde am 07.12.2026 erstellt und ist ausschließlich für den persönlichen Gebrauch lizenziert.\n"
        "Audi will weitere 12.500 Jobs streichen.\n"
        "Die Presse auf Google als bevorzugte Nachrichtenquelle hinzufügen.\n"
        "Haben Sie Fehler entdeckt? Dann weisen Sie uns gern darauf hin."
    )
    assert clean_body(body) == "Audi will weitere 12.500 Jobs streichen."


def test_config_lines_removed():
    body = "Text der Meldung.\nDas ist eine Nachricht.\n- showPaywall:\n  false\n- isSubscriber:\n  false\n- isPaid: false"
    assert clean_body(body) == "Text der Meldung.\nDas ist eine Nachricht."


def test_learned_lines_ignore_digits():
    a = "Diese Nachricht wurde am 06.12.2026 im Programm Deutschlandfunk gesendet."
    b = "Diese Nachricht wurde am 07.12.2026 im Programm Deutschlandfunk gesendet."
    assert norm_line(a) == norm_line(b)
    learned = {line_hash(norm_line(a))}
    assert clean_body("Inhalt eins.\n" + b, learned) == "Inhalt eins."


def test_candidate_lines_unique_and_bounded():
    body = "kurz\n" + "Wiederholte Zeile mit Inhalt\n" * 3 + "x" * 400
    c = candidate_lines(body)
    assert list(c.values()) == ["wiederholte zeile mit inhalt"]


def test_consent_detection():
    assert is_consent_page("https://www.derstandard.at/consent/tcf/story/123", "Text")
    assert is_consent_page("https://www.golem.de/sonstiges/zustimmung/auswahl.html?from=x", "")
    assert is_consent_page("https://x.de/a", "Besuchen Sie Golem.de wie gewohnt mit Werbung und Tracking, indem Sie zustimmen")
    assert not is_consent_page("https://www.tagesschau.de/inland/wahl-100.html", "Die Wahl in Sachsen-Anhalt …")
    # Video-Hinweis über einem echten Artikel ist keine Sperrseite
    assert not is_consent_page("https://www.france24.com/en/x", "To display this content from YouTube, you must enable advertisement tracking and audience measurement.")


# ---------------------------------------------------------------- Abruf
def test_jsonld_body_respects_paywall():
    free = '<script type="application/ld+json">{"@type":"NewsArticle","articleBody":"Erster Absatz. Zweiter Absatz."}</script>'
    assert jsonld_body(free) == "Erster Absatz. Zweiter Absatz."
    graph = '<script type="application/ld+json">{"@graph":[{"@type":"WebPage"},{"@type":["NewsArticle"],"articleBody":"<p>A</p><p>B</p>"}]}</script>'
    assert jsonld_body(graph) == "A\nB"
    paid = '<script type="application/ld+json">{"@type":"NewsArticle","isAccessibleForFree":"False","articleBody":"geheim"}</script>'
    assert jsonld_body(paid) is None


def test_feed_body_and_rewrite():
    e = {"content": [{"value": "<p>Absatz eins</p><p>Absatz <b>zwei</b></p>"}]}
    assert feed_body(e) == "Absatz eins\nAbsatz zwei"
    assert html_text(None) is None
    cfg = {"link_rewrite": ["/feed/view/", "/"]}
    assert rewrite_link("https://news.un.org/feed/view/en/story/2026/12/1", cfg) == "https://news.un.org/en/story/2026/12/1"
    assert rewrite_link("https://x.org/a", {}) == "https://x.org/a"


def test_finish_sets_status():
    art = SimpleNamespace(lead="Kurz", body_text=None, is_teaser_only=True, extract_status=None, state="new")
    finish(art, Fetched("Abo-Hinweis", "ok"), set())
    assert (art.extract_status, art.is_teaser_only, art.body_text) == ("teaser", True, None)
    art = SimpleNamespace(lead="Kurz", body_text="x", is_teaser_only=True, extract_status="feed", state="new")
    finish(art, Fetched("Satz. " * 200, "feed"), set())
    assert art.extract_status == "feed" and not art.is_teaser_only and art.state == "extracted"
    art = SimpleNamespace(lead="", body_text=None, is_teaser_only=True, extract_status=None, state="new")
    finish(art, Fetched(None, "http_403"), set())
    assert art.extract_status == "http_403"


# ---------------------------------------------------------------- Merge
def test_merge_decision():
    # absolut
    assert merge_decision(0.93, 0.95, None, None, 1, 1, 0.0)
    # große, fragmentierte Story (Sachsen-Anhalt 12/2026)
    assert merge_decision(0.883, 0.993, 0.882, 0.896, 292, 119, 0.54)
    # nahe Centroids, aber andere Akteure → nicht
    assert not merge_decision(0.870, 0.967, 0.885, 0.860, 5, 8, 0.38)
    assert not merge_decision(0.880, 0.990, 0.890, 0.890, 30, 20, 0.10)
    # Einzelartikel nie relativ
    assert not merge_decision(0.90, 0.99, 0.90, None, 1, 20, 0.5)
    assert not merge_decision(None, 0.99, 0.9, 0.9, 10, 10, 0.5)
    # Folgeereignis (Anfänge 4 Tage auseinander): nicht relativ, absolut nur mit Zuschlag
    assert not merge_decision(0.883, 0.993, 0.882, 0.896, 292, 119, 0.54, gap_h=96)
    assert not merge_decision(0.93, 0.95, None, None, 1, 1, 0.0, gap_h=96)
    assert merge_decision(0.98, 0.99, None, None, 1, 1, 0.0, gap_h=96)


# ---------------------------------------------------------------- Suche
def test_search_tsquery():
    from app.chat.tools import search_tsquery

    assert search_tsquery("Wahlen in Sachsen-Anhalt") == "wahl:* & sachs:* & anhalt:*"
    assert search_tsquery("Ukraine") == "ukrain:*"
    assert search_tsquery("in der") is None


def test_rrf_prefers_both():
    from app.chat.tools import _rrf

    sc = _rrf([1, 2, 3], [3, 4])
    assert max(sc, key=sc.get) == 3


# ---------------------------------------------------------------- Belegprüfung im Chat
ANSWER = """**Einordnung: irreführend**

Fazit.

### Teilaussagen
- „Der Mindestlohn liegt bei 15 Euro“ – stimmt: laut [Destatis](https://destatis.de/x) seit 2026.
- „Das ist ungerecht“ – Meinung: Wertung.
- „Keiner weiß es“ – nicht überprüfbar: keine Daten.
- **„Alle profitieren“** – falsch: [Studie](https://doi.org/1) zeigt Ausnahmen.

### Kontext
Mehr."""


def test_teilaussagen_parsing():
    from app.verify.claims import teilaussagen

    st = teilaussagen(ANSWER)
    assert len(st) == 2
    assert st[0].startswith("„Der Mindestlohn liegt bei 15 Euro“ – stimmt: laut Destatis seit 2026")
    assert "Studie zeigt Ausnahmen" in st[1]


def test_claim_material_and_apply():
    from app.verify.claims import apply, build_prompt, material
    from app.verify.evidence import Check

    msgs = [
        SimpleNamespace(role="assistant", content=[{"type": "tool_use", "id": "t1", "name": "destatis_table", "input": {}},
                                                   {"type": "text", "text": "x", "citations": [{"cited_text": "Web-Zitat mit Inhalt über den Mindestlohn", "title": "BMAS"}]}]),
        SimpleNamespace(role="user", content=[{"type": "tool_result", "tool_use_id": "t1", "content": "Der gesetzliche Mindestlohn beträgt seit 1. Januar 2026 15,00 Euro je Stunde."}]),
    ]
    mat = material(msgs)
    assert mat[0][0] == "Web: BMAS" and mat[1][1].startswith("Der gesetzliche Mindestlohn")
    user, qmap = build_prompt(["A", "B"], mat)
    assert "[Q2] " + mat[1][0] in user and qmap["Q2"] == 1
    checks = [
        Check(id="S1", source="Q2", quote="Mindestlohn beträgt seit 1. Januar 2026 15,00 Euro", verdict="belegt"),
        Check(id="S2", source="Q1", quote="erfundenes Zitat das nirgends steht", verdict="belegt"),
    ]
    items = apply(["A", "B"], checks, qmap, mat)
    assert items[0]["verdict"] == "belegt" and items[0]["source"] == mat[1][0]
    assert items[1]["verdict"] == "zitat_fehlt"


def test_evidence_shared_blocks_consistent():
    from app.verify.evidence import build_prompt, source_block, statement_block

    st = [("facts", 0, {"text": "Fakt", "article_ids": [2, 1]})]
    texts = {1: ("A", "Text eins"), 2: ("B", "Text zwei")}
    user, qmap = build_prompt(st, texts)
    src, qid = source_block([1, 2], texts)
    assert user == src + "\n" + statement_block(st, qid)
    assert qmap == {"Q1": 1, "Q2": 2}


def test_title_match_and_pairs():
    from app.cluster.clusterer import title_match, title_pair_ok

    k = "ältester mensch der welt mit 117 jahren gestorben"
    assert title_match(1.0, 0.90, k, k)  # wortgleiche Agenturmeldung, Embedding nur 0,90
    assert not title_match(1.0, 0.86, k, k)  # Inhalt zu verschieden
    assert title_match(0.65, 0.93, "why is canada launching its first foreign spy agency", "canada will launch its first foreign spy agency")
    assert not title_match(0.65, 0.90, "sozialhilfereform im nationalrat beschlossen", "öbb-reform im nationalrat beschlossen")
    # wiederkehrende Sendungen: andere Zahlen → kein Treffer; zu kurze Überschriften nie
    assert not title_match(0.93, 0.95, "tagesschau 20:00 uhr, 11.12.2026", "tagesschau 20:00 uhr, 12.12.2026")
    assert not title_match(1.0, 0.99, "tagesthemen 21:45 uhr", "tagesthemen 21:45 uhr")
    # Zusammenführen: kleine Story mit Treffer ja, zwei große Storys wegen einer Agenturkopie nein
    assert title_pair_ok(1, 30, 1, 0.90)
    assert not title_pair_ok(1, 60, 111, 0.95)
    assert title_pair_ok(3, 37, 53, 0.94)
    assert not title_pair_ok(3, 37, 53, 0.90)

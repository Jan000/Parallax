from datetime import UTC, datetime

from app.projects.service import Ref, bibliography

ACC = datetime(2026, 12, 6, tzinfo=UTC)
WEB = Ref("web", "Siegmund will Ministerpräsident werden", "https://www.tagesschau.de/x", "tagesschau.de", datetime(2026, 12, 5, 18, 0, tzinfo=UTC))
STUDY = Ref("article", "Long-term employment effects of the minimum wage in Germany", "https://doi.org/10.1/x", "Elsevier", None,
            ["Marco Caliendo", "Linda Wittbrodt", "Carsten Schröder"], 2024, "Labour Economics", "10.1/x")


def test_styles():
    apa = bibliography([STUDY, WEB], "apa", ACC).splitlines()
    assert apa[0] == "Caliendo, M., Wittbrodt, L., & Schröder, C. (2024). Long-term employment effects of the minimum wage in Germany. *Labour Economics*. https://doi.org/10.1/x"
    assert apa[1] == "tagesschau.de. (2026, 5. Dezember). *Siegmund will Ministerpräsident werden*. https://www.tagesschau.de/x"
    harv = bibliography([WEB], "harvard", ACC)
    assert "(Zugriff: 06.12.2026)" in harv and harv.startswith("tagesschau.de (2026)")
    din = bibliography([STUDY], "din", ACC)
    assert din.startswith("CALIENDO, Marco; WITTBRODT, Linda; SCHRÖDER, Carsten. Long-term") and "DOI: 10.1/x" in din


def test_bibtex_ris():
    b = bibliography([STUDY, WEB], "bibtex", ACC)
    assert "@article{caliendo2024longterm," in b and "author = {Marco Caliendo and Linda Wittbrodt and Carsten Schröder}" in b
    assert "@online{" in b and "urldate = {2026-12-06}" in b
    r = bibliography([STUDY], "ris", ACC)
    assert r.startswith("TY  - JOUR") and "AU  - Caliendo, Marco" in r and "DO  - 10.1/x" in r and r.strip().endswith("ER  -")


def test_bibliography_punctuation_and_tracking():
    from datetime import UTC, datetime

    from app.projects.service import Ref, bibliography

    r = Ref(kind="web", title="Woher kommen die Stimmen?", url="https://dw.com/a?maca=de-rss", publisher="DW", date=datetime(2026, 12, 5, tzinfo=UTC))
    out = bibliography([r], "apa")
    assert "*Woher kommen die Stimmen?* https://dw.com/a" in out and "maca" not in out

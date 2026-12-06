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

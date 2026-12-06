from app.speech.text import clean, markdown_speech, sentences


def test_clean_links_abbrev_units():
    t = clean("Laut [tagesschau.de](https://www.tagesschau.de/a.html) steigt der Preis z. B. um 5 % auf 3 Mio. € am 06.12.2026 (https://x.y).")
    assert "http" not in t and "[" not in t
    assert "zum Beispiel" in t and "5 Prozent" in t and "Millionen" in t
    assert "6. Dezember 2026" in t


def test_version_numbers_not_dates():
    assert "5.5" in clean("Claude Opus 5.5 hat analysiert.")


def test_sentences_split():
    s = sentences("**Fett** ist hier. Zweiter Satz! Dritter?\n\n- Punkt eins\n- Punkt zwei")
    assert s == ["Fett ist hier.", "Zweiter Satz!", "Dritter?", "Punkt eins.", "Punkt zwei."]


def test_markdown_sections():
    out = markdown_speech("T", "Einleitung.\n\n## Teil A\nText A.\n\n**Teil B**\n- Punkt")
    assert [x["heading"] for x in out["sections"]] == [None, "Teil A", "Teil B"]
    assert out["sentence_count"] == 5


def test_briefing_due_fixed_times():
    from datetime import datetime
    from types import SimpleNamespace

    from app.briefing.generate import due, next_run

    cfg = SimpleNamespace(briefing_interval_h=0, briefing_times=["07:00", "18:00"], briefing_from_hour=7, briefing_to_hour=22)
    assert due(cfg, datetime(2026, 12, 6, 7, 3), None)
    assert not due(cfg, datetime(2026, 12, 6, 7, 3), datetime(2026, 12, 6, 7, 0, 30))
    assert not due(cfg, datetime(2026, 12, 6, 7, 30), None)
    assert next_run(cfg, datetime(2026, 12, 6, 9, 0), datetime(2026, 12, 6, 7, 1)) == datetime(2026, 12, 6, 18, 0)
    cfg.briefing_interval_h = 2
    assert due(cfg, datetime(2026, 12, 6, 9, 5), datetime(2026, 12, 6, 7, 1))


def test_no_split_after_ordinals_and_initials():
    s = sentences("Die Wahl ist am 8. Dezember im Landtag. Donald J. Trump äußerte sich. Seit 2026. Ende.")
    assert s == ["Die Wahl ist am 8. Dezember im Landtag.", "Donald J. Trump äußerte sich.", "Seit 2026.", "Ende."]
    assert sentences("Am 6.12. Abstimmung.") == ["Am 6. Dezember Abstimmung."]
    assert sentences("Der 2. Weltkrieg endete 1945. Danach kam der Wiederaufbau.") == ["Der 2. Weltkrieg endete 1945.", "Danach kam der Wiederaufbau."]

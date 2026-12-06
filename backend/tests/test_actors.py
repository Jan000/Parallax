

def test_kind_indirect():
    from app.research.actors import _kind

    p = 'Siegmund habe angekündigt, nur mit absoluter Mehrheit zu regieren. Er sagte: „Wir sind bereit.“'
    assert _kind("direkt", "Siegmund habe angekündigt, nur mit absoluter Mehrheit zu regieren", p) == "indirekt"
    assert _kind("direkt", "Wir sind bereit.", p) == "direkt"
    assert _kind("indirekt", "x", p) == "indirekt"


def test_kind_after_closing_quote():
    from app.research.actors import _kind

    p = 'Sie sagte: "Das geht nicht." Der Kandidat habe angekündigt, nur mit Mehrheit zu regieren.'
    assert _kind("direkt", "Der Kandidat habe angekündigt, nur mit Mehrheit zu regieren.", p) == "indirekt"
    assert _kind("direkt", "Das geht nicht.", p) == "direkt"
    assert _kind("direkt", "Das geht nicht.", "Er sagte: „Das geht nicht.“") == "direkt"

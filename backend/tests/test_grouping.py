from types import SimpleNamespace

from app.cluster.grouping import CATEGORIES, _norm_category, build_prompt


def test_norm_category():
    assert _norm_category("politik deutschland") == "Politik Deutschland"
    assert _norm_category("Sport") == "Sport"
    assert _norm_category("Kultur") == "Kultur & Medien"
    assert _norm_category("Quatsch") == "Panorama"
    assert set(CATEGORIES) >= {"Panorama", "International"}


def test_build_prompt_lists_groups_and_stories():
    g = SimpleNamespace(id=7, label="Ukraine-Krieg", category="International")
    st = SimpleNamespace(id=42, source_count=5, title="Angriff auf Kiew", top_entities=["Kiew", "Selenskyj"])
    p = build_prompt([(g, ["Titel A", "Titel B"])], [st])
    assert "[G7] Ukraine-Krieg (International): Titel A | Titel B" in p
    assert "[42] (5 Quellen) Angriff auf Kiew | Kiew, Selenskyj" in p
    assert "keine" in build_prompt([], [st])

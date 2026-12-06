from types import SimpleNamespace

from app.cluster.grouping import CATEGORIES, Assignment, GroupingOut, NewTopic, _norm_category, build_prompt, plan_assignments


def test_norm_category():
    assert _norm_category("politik deutschland") == "Politik Deutschland"
    assert _norm_category("Kultur") == "Kultur & Medien"
    assert _norm_category("Quatsch") == "Panorama"
    assert "Sport" in CATEGORIES


def test_build_prompt():
    g = SimpleNamespace(id=7, label="Ukraine-Krieg", category="International")
    st = SimpleNamespace(id=42, source_count=5, title="Angriff auf Kiew", top_entities=["Kiew"], category=None)
    single = SimpleNamespace(id=9, source_count=2, title="Einzeln", top_entities=[], category="Sport")
    p = build_prompt([(g, ["A", "B"])], [single], [st])
    assert "[G7] Ukraine-Krieg (International): A | B" in p
    assert "[9] (2 Quellen) Einzeln |  | Sport" in p
    assert p.rstrip().endswith("[42] (5 Quellen) Angriff auf Kiew | Kiew")


def A(story, target, cat="Sport"):
    return Assignment(story=story, target=target, category=cat)


def test_plan_new_topic_needs_two_stories():
    out = GroupingOut(
        new_topics=[NewTopic(key="N1", label="Bundesliga", category="Sport"), NewTopic(key="N2", label="Solo", category="Sport")],
        assignments=[A(1, "N1"), A(9, "N1"), A(2, "N2"), A(3, "G5", "International"), A(4, "G99"), A(8, "E")],
        duplicates=[],
    )
    plan, topics = plan_assignments(out, new_ids={1, 2, 3, 4, 5}, single_ids={8, 9}, existing={"G5"})
    assert plan[1] == ("N1", "Sport") and plan[9] == ("N1", "Sport")  # Einzelmeldung 9 zieht ins neue Dachthema
    assert plan[2] == ("E", "Sport")  # N2 hätte nur eine Story
    assert plan[3][0] == "G5"
    assert plan[4][0] == "E"  # unbekanntes Dachthema
    assert plan[5] == ("E", "Panorama")  # vom Modell vergessen
    assert 8 not in plan  # bleibt Einzelmeldung
    assert set(topics) == {"N1"}

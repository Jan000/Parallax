"""Einblicke: Index-Berechnung, Namenszusammenführung, Ko-Nennungen (ohne Datenbank)."""
import collections

from app.insights.attention import canonical_names, cooccurrence, edge_stats, index_matrix, is_person_like


def test_index_equal_shares_is_one():
    # Beide Bubbles geben dem Thema 10 % – unabhängig von ihrer Größe → Index 1
    m = index_matrix({("t", 1): 100, ("t", 2): 10}, {1: 1000, 2: 100}, ["t"])["t"]
    assert abs(m[1]["index"] - 1) < 1e-9 and abs(m[2]["index"] - 1) < 1e-9
    assert m[1]["share"] == 0.1 and m[2]["n"] == 10


def test_index_each_bubble_counts_equally():
    # Große Bubble 5 %, kleine 20 %: Bezug ist der ungewichtete Mittelwert, nicht der große Pool
    m = index_matrix({("t", 1): 500, ("t", 2): 2000}, {1: 10000, 2: 10000}, ["t"])["t"]
    assert m[2]["index"] > 1.5 and m[1]["index"] < 0.5
    assert abs((m[1]["index"] + m[2]["index"]) / 2 - 1) < 1e-9


def test_index_smoothing_dampens_tiny_bubbles():
    # 3 von 10 Artikeln (30 %) in einer Minibubble darf nicht wie 30 % zählen
    m = index_matrix({("t", 1): 100, ("t", 2): 3}, {1: 10000, 2: 10}, ["t"])["t"]
    assert m[2]["share"] == 0.3
    assert m[2]["index"] < 10  # ungeglättet wäre es ~1,9 / ~0,99 ≈ 30-fach


def test_canonical_names_only_unique():
    freq = collections.Counter({"Ulrich Siegmund": 50, "Siegmund": 30, "Müller": 20, "Sepp Müller": 10, "Thomas Müller": 9})
    alias = canonical_names(freq)
    assert alias["Siegmund"] == "Ulrich Siegmund"
    assert "Müller" not in alias  # zwei ähnlich häufige volle Namen → nicht raten
    alias = canonical_names(collections.Counter({"Ulrich Siegmund": 90, "Herr Siegmund": 5, "Siegmund": 30}))
    assert alias["Siegmund"] == "Ulrich Siegmund"  # klar dominierender voller Name


def test_person_heuristic():
    assert is_person_like("Donald Trump") and is_person_like("Ursula von der Leyen")
    assert not is_person_like("AfD") and not is_person_like("Sachsen-Anhalt") and not is_person_like("G20 Gipfel 2026")
    for x in ("Die Linke", "Eintracht Frankfurt", "Hong Kong", "Brand Keys Emotion Engagement Analysis", "Landtag von Sachsen-Anhalt", "Magdeburger Landtag", "FC Bayern", "Europäischen Union", "New York"):
        assert not is_person_like(x), x


def test_cooccurrence_nodes_and_edges():
    lists = [["Merz", "Klingbeil", "SPD"], ["Merz", "Klingbeil"], ["Merz", "SPD", "Klingbeil"], ["Friedrich Merz", "Söder"]]
    g = cooccurrence(lists, "Merz", limit=5)
    names = [n["name"] for n in g["nodes"]]
    assert names[0] == "Klingbeil" and "Friedrich Merz" not in names  # Namensvariante des Zentrums zählt nicht
    edges = {(e["a"], e["b"]): e["weight"] for e in g["edges"]}
    assert edges[("Merz", "Klingbeil")] == 3
    assert ("Klingbeil", "SPD") not in edges  # nur 2 gemeinsame Artikel und nicht über dem Zufall
    assert g["articles"] == 4


def test_cooccurrence_drops_genitive_and_lowercase():
    lists = [["Ulrich Siegmund", "Siegmunds", "eigenen Partei", "Landesverband dieser Partei", "Partei", "AfD"], ["Ulrich Siegmund", "Siegmund", "AfD"]]
    g = cooccurrence(lists, "Ulrich Siegmund")
    assert [n["name"] for n in g["nodes"]] == ["AfD"]


def test_network_edges_by_significance_not_fixed_count():
    # Anna–Berta gehören zusammen (immer gemeinsam), Carl kommt mit allen gleich oft vor (kein Bezug über Zufall)
    lists = ([["Merz", "Anna", "Berta"]] * 12 + [["Merz", "Carl", "Dora"]] * 8 + [["Merz", "Carl"]] * 8
             + [["Merz", "Emil"]] * 30 + [["Merz", "Anna", "Berta", "Carl"]] * 2)
    g = cooccurrence(lists, "Merz", limit=50, layout=True)
    inner = {(e["a"], e["b"]): e for e in g["edges"] if e["a"] != "Merz"}
    assert ("Anna", "Berta") in inner and inner[("Anna", "Berta")]["z"] >= 3
    assert ("Carl", "Dora") in inner
    assert ("Anna", "Carl") not in inner  # zu selten gemeinsam
    deg = collections.Counter(x for k in inner for x in k)
    assert deg["Emil"] == 0 and deg["Anna"] == 1  # Grad ergibt sich aus den Daten, keine feste Zahl
    assert all(-1 <= n["x"] <= 1 and -1 <= n["y"] <= 1 for n in g["nodes"]) and g["center_xy"] == [0.0, 0.0]
    assert cooccurrence(lists, "Merz", limit=50, layout=True)["nodes"] == g["nodes"]  # deterministisch


def test_edge_stats():
    st, lift, z = edge_stats(10, 10, 10, 100)  # erwartet 1, beobachtet 10
    assert abs(st - 1.0) < 1e-9 and abs(lift - 10) < 1e-9 and z > 8


def test_network_excludes_media_names():
    lists = [["Merz", "WELT", "WELT.de", "Lars Klingbeil"]] * 3
    g = cooccurrence(lists, "Merz", limit=20, exclude={"welt"})
    assert [n["name"] for n in g["nodes"]] == ["Lars Klingbeil"]

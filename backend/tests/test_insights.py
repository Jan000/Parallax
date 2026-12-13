"""Einblicke: Index-Berechnung, Namenszusammenführung, Ko-Nennungen (ohne Datenbank)."""
import math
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


# ---------------------------------------------------------------- Satzebene, Register, Gruppen, KI-Absicherung
from app.insights.attention import communities, sentences  # noqa: E402
from app.insights.entities import accept_canonical  # noqa: E402
from app.insights.relations import build_prompt, chunks, ordered_pairs  # noqa: E402


def test_sentences_split():
    assert sentences("Merz trifft Klingbeil. Danach spricht Söder in München! Kurz.") == [
        "Merz trifft Klingbeil.", "Danach spricht Söder in München!"]


def test_sentence_level_edges_and_examples():
    # Anna und Berta stehen oft im selben Artikel, aber nie im selben Satz → keine Kante auf Satzebene
    ents = [["Merz", "Anna Alt", "Berta Bach", "Carl Cron"]] * 6
    texts = ["Anna Alt kritisiert Carl Cron scharf. Ganz woanders äußerte sich Berta Bach zum Wetter. Merz schwieg dazu lange."] * 6
    texts += ["Ein ganz anderer Satz ohne Bezug zu irgendwem hier."] * 0
    g = cooccurrence(ents + [["Merz", "Dora Dahl"]] * 30, "Merz", limit=20, texts=texts + ["Dora Dahl sprach heute lange."] * 30,
                     examples=2, article_ids=list(range(100, 136)))
    inner = {(e["a"], e["b"]) for e in g["edges"] if e["a"] != "Merz"}
    assert ("Anna Alt", "Carl Cron") in inner and ("Anna Alt", "Berta Bach") not in inner
    assert g["unit"] == "sentence"
    ex = g["examples"]["Anna Alt␟Carl Cron"]
    assert len(ex) == 2 and ex[0][0] == 100 and "kritisiert" in ex[0][1]


def test_registry_merges_and_hides():
    reg = {"Netanyahu": ("Benjamin Netanjahu", "person"), "Benjamin Netanjahu": ("Benjamin Netanjahu", "person"),
           "Tragendes": ("Tragendes", "noise"), "CDU-Chef": ("CDU-Chef", "role")}
    ents = [["Merz", "Netanyahu", "Tragendes", "CDU-Chef"], ["Merz", "Benjamin Netanjahu"], ["Merz", "Netanyahu"]]
    g = cooccurrence(ents, "Merz", limit=20, registry=reg)
    nodes = {n["name"]: n for n in g["nodes"]}
    assert set(nodes) == {"Benjamin Netanjahu"} and nodes["Benjamin Netanjahu"]["count"] == 3
    assert nodes["Benjamin Netanjahu"]["kind"] == "person"


def test_communities_deterministic():
    edges = [("A", "B", 1.0), ("B", "C", 1.0), ("A", "C", 1.0), ("X", "Y", 1.0), ("Y", "Z", 1.0), ("X", "Z", 1.0), ("C", "X", 0.1)]
    g1 = communities(list("ABCXYZQ"), edges)
    assert g1 == communities(list("ABCXYZQ"), edges)
    assert g1["A"] == g1["B"] == g1["C"] != g1["X"] == g1["Y"] == g1["Z"] and g1["Q"] == -1


def test_accept_canonical_guard():
    known = {"benjamin netanjahu", "sachsen-anhalt"}
    assert accept_canonical("Netanyahu", "Benjamin Netanjahu", known) == "Benjamin Netanjahu"
    assert accept_canonical("Deutschen Bundestag", "Bundestag", known) == "Bundestag"  # steckt im Original
    assert accept_canonical("Saxony-Anhalt", "Sachsen-Anhalt", known) == "Sachsen-Anhalt"
    assert accept_canonical("Müller", "Thomas Müller", known) == "Müller"  # erfunden/nicht belegt → bleibt


def test_relations_prompt_maps_ids():
    net = {"articles": 10, "nodes": [{"name": "Anna", "community": 0}, {"name": "Berta", "community": 0}],
           "edges": [{"a": "Merz", "b": "Anna", "weight": 5}, {"a": "Anna", "b": "Berta", "weight": 4, "z": 5.0, "lift": 3.0}],
           "examples": {"Anna␟Berta": [(77, "Anna lobt Berta."), (78, "Berta antwortet Anna.")]}}
    prompt, pairs, ex = build_prompt("Merz", net)
    assert pairs == {"P1": ("Anna", "Berta")} and ex == {"E1": 77, "E2": 78}
    assert "G0: Anna, Berta" in prompt and "E2: Berta antwortet Anna." in prompt


def test_relations_prompt_prefers_important_pairs():
    net = {"articles": 10, "nodes": [{"name": n, "rank": i + 1, "community": 0} for i, n in enumerate(["Anna", "Berta", "Carl", "Dora"])],
           "edges": [{"a": "Carl", "b": "Dora", "weight": 9, "z": 20.0}, {"a": "Anna", "b": "Berta", "weight": 4, "z": 3.5}],
           "examples": {"Carl\u241fDora": [(1, "Carl und Dora.")], "Anna\u241fBerta": [(2, "Anna und Berta.")]}}
    _prompt, pairs, _ex = build_prompt("Merz", net)
    assert pairs["P1"] == ("Anna", "Berta")  # wichtigere Namen zuerst, auch bei geringerem z


def test_relations_blocks_without_groups():
    net = {"articles": 10, "nodes": [{"name": n, "rank": i + 1, "community": 0} for i, n in enumerate(["Anna", "Berta", "Carl"])],
           "edges": [{"a": "Anna", "b": "Berta", "weight": 4, "z": 4.0}, {"a": "Anna", "b": "Carl", "weight": 4, "z": 4.0},
                     {"a": "Berta", "b": "Carl", "weight": 4, "z": 4.0}],
           "examples": {f"{a}\u241f{b}": [(1, f"{a} und {b}.")] for a, b in [("Anna", "Berta"), ("Anna", "Carl"), ("Berta", "Carl")]}}
    order = ordered_pairs("Merz", net)
    assert order[0] == ("Anna", "Berta") and len(order) == 3
    prompt, pairs, _ = build_prompt("Merz", net, only=order[2:], groups=False)
    assert list(pairs.values()) == [("Berta", "Carl")] and "G0:" not in prompt and "Gruppen und Lesehilfe entfallen" in prompt
    assert [len(c) for c in chunks(list(range(130)), 60)] == [60, 60, 10]


def test_verify_estimate_uses_cache():
    from decimal import Decimal
    from types import SimpleNamespace

    from app.insights.relations import verify_estimate_eur

    cfg = SimpleNamespace(verify_model="claude-haiku-5-5", price_overrides=None, usd_eur_rate=Decimal("1"))
    one, many = verify_estimate_eur(cfg, 10), verify_estimate_eur(cfg, 150)
    assert 0 < one < 0.02 and many < 0.06  # gemessen: 39 Aussagen ≈ 0,014 €
    assert verify_estimate_eur(cfg, 0) == 0.0


def test_place_tail_near_neighbors():
    from app.insights.global_net import _place_tail

    laid = {"A": (0.5, 0.5), "B": (-0.5, -0.5)}
    pos = _place_tail(["A", "B", "C", "D", "E"], laid, {"C": [("A", 1.0)], "D": [("C", 1.0)]}, {"E": 7})
    assert abs(pos["C"][0] - 0.5) < 0.05 and abs(pos["D"][0] - 0.5) < 0.1  # Kette: D hängt an C
    assert math.hypot(*pos["E"]) > 1.0  # ohne Nachbarn und ohne bekannte Gruppe: außen


def test_genitive_aliases_to_full_name():
    from app.insights.global_net import genitive_aliases

    freq = collections.Counter({"Johann Wadephul": 60, "Wadephuls": 4, "Merz": 50, "Merzs": 2, "Anna Weber": 3, "Paul Weber": 3, "Webers": 2})
    a = genitive_aliases(freq, {})
    assert a["Wadephuls"] == "Johann Wadephul" and a["Merzs"] == "Merz" and "Webers" not in a  # mehrdeutig bleibt

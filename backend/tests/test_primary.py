from app.research.primary import _genesis_csv


def test_genesis_csv():
    raw = ("Tabelle: 61111-0002\nVPI;;;\n;;Index;Veränderung zum Vormonat\n;;2020=100;in (%)\n"
           "2025;Dezember;121,0;+0,1\n2026;Januar;122,8;+0,1\n;Februar;123,1;+0,2\n;März;...;...\n__________\nStand: 01.12.2026\n").encode()
    r = _genesis_csv(raw, 2)
    assert r["header"][2] == ";;Index;Veränderung zum Vormonat"
    assert r["rows"] == ["2026;Januar;122,8;+0,1", "2026;Februar;123,1;+0,2"] and r["truncated"] and r["notes"] == ["Stand: 01.12.2026"]


def test_genesis_csv_stichtag():
    r = _genesis_csv("Tabelle: 12411-0001\nBevölkerung;\n;Anzahl\n31.12.1950;50958125\n31.12.2025;83467117\n".encode(), 5)
    assert r["header"] == ["Tabelle: 12411-0001", "Bevölkerung;", ";Anzahl"] and len(r["rows"]) == 2

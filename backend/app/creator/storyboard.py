"""KI-Storyboard für animierte Videos (optional; ohne Storyboard rendert das Video klassisch).

Die KI schreibt keinen Code, sondern wählt Bausteine aus einer festen Bibliothek (BLOCKS) und verankert jeden an einer
Wortgruppe des gesprochenen Texts. Danach prüft `validate` jeden Baustein deterministisch:
- Zahlen in Grafiken müssen im Material, Skript oder auf den Karten vorkommen,
- Zitate müssen wörtlich im Material stehen, Quellen-IDs existieren, Regionen in den Kartendaten,
- Schlagzeilen kommen aus der Datenbank (nur Quellen-IDs von der KI), die Abdeckung je Medien-Bubble ebenfalls.
Was nicht passt, fällt weg (mit Grund in storyboard.dropped). Textaussagen der Bausteine (Zeitachse, Ablauf,
Gegenüberstellung, Sicht der Medienlager) prüft zusätzlich die Belegprüfung (creator/check.py, Bereich „beats“).
Gerendert wird lokal in creator/video.py (Storyboard-Modus).
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from app.creator import geo
from app.creator.voice import parts_of

PURPOSE = "creator"
MAX_TOKENS = 16000
DEFAULT_OUTPUT = 3500

BLOCKS: dict[str, str] = {
    "kinetic": "Schlüsselsatz groß als bewegte Schrift. text = 2–8 Wörter WÖRTLICH aus dem gesprochenen Abschnitt.",
    "number": "Eine Zahl zählt groß hoch. value = Zahl genau wie im Material (z. B. „11.334“, „24,7 %“), label = was sie bedeutet (max. 60 Zeichen).",
    "bars": "Balkenvergleich gleicher Einheit. items = 2–5 × {label, value (Zahl), shown (Anzeige mit Einheit)}.",
    "line": "Verlauf über die Zeit. items = 3–10 × {label (Jahr/Datum), value, shown}, chronologisch; title = was gemessen wird.",
    "donut": "Anteil als Ring. value = Prozentzahl wie im Material (0–100), label = Anteil woran.",
    "icons": "„X von Y“ als Symbolraster. value = X, total = Y (ganze Zahlen aus dem Material), label = was gezählt wird.",
    "parliament": "Sitze/Stimmen im Halbkreis mit Mehrheitslinie. items = Gruppen {label, value (Sitze/Stimmen)}, total = Gesamtzahl, needed = nötige Mehrheit (optional).",
    "steps": "Ablauf in Schritten (z. B. Wahlgänge, Verfahren). items = 2–5 × {label (max. 40 Zeichen)}, active = Nummer des aktuellen Schritts (1-basiert, optional).",
    "timeline": "Zeitachse. items = 2–5 × {label (Datum wie im Material), text (max. 70 Zeichen)}, chronologisch.",
    "quote": "Zitat. text = WÖRTLICH aus dem Material (max. 200 Zeichen), by = wer es gesagt hat (mit Funktion/Partei).",
    "headlines": "Schlagzeilen-Einspieler: refs = 2–4 Quellen-IDs; Überschriften und Medien kommen aus der Datenbank.",
    "map": "Karte. region = Land oder Bundesland (deutscher Name), label = kurzer Bezug (max. 50 Zeichen).",
    "versus": "Gegenüberstellung zweier Positionen/Werte. items = genau 2 × {label (wer/was), text (max. 90 Zeichen)}.",
    "bubbles": "Wie Medienlager das Thema darstellen. items = 2–4 × {label (Name der Bubble wie im Material), text (max. 90 Zeichen, aus „Darstellung …“/„Sicht …“)}.",
    "coverage": "Wer berichtet? Balken je Medien-Bubble (Daten aus Parallax; nur bei Storys).",
    "card": "Eine vorhandene Faktenkarte zeigen. card = Nummer der Karte.",
    "verdict": "Urteil der Behauptungsprüfung (nur bei Faktenchecks).",
}
BLOCK_LABELS = {"kinetic": "Kernsatz", "number": "Große Zahl", "bars": "Balken", "line": "Verlauf", "donut": "Anteil", "icons": "X von Y",
                "parliament": "Sitzverteilung", "steps": "Ablauf", "timeline": "Zeitachse", "quote": "Zitat", "headlines": "Schlagzeilen",
                "map": "Karte", "versus": "Gegenüberstellung", "bubbles": "Medienlager", "coverage": "Wer berichtet?", "card": "Faktenkarte",
                "verdict": "Urteil"}
NUMERIC = {"number", "bars", "line", "donut", "icons", "parliament"}
TEXTUAL = {"timeline", "steps", "versus", "bubbles"}  # Textaussagen → Belegprüfung
TRANSITIONS = ("auto", "push", "zoom", "wipe", "fade")


class Item(BaseModel):
    label: str = ""
    value: float | None = None
    shown: str = ""
    text: str = ""


class Beat(BaseModel):
    part: str = Field(description="Abschnitt: hook, seg0, seg1 … oder outro")
    at: str = Field(description="1–4 Wörter WÖRTLICH aus dem gesprochenen Text dieses Abschnitts, ab denen der Baustein erscheint")
    block: Literal["kinetic", "number", "bars", "line", "donut", "icons", "parliament", "steps", "timeline", "quote",
                   "headlines", "map", "versus", "bubbles", "coverage", "card", "verdict"]
    title: str = Field("", description="Optionale kurze Überschrift im Bild (max. 50 Zeichen)")
    text: str = ""
    value: str = ""
    label: str = ""
    by: str = ""
    total: float | None = None
    needed: float | None = None
    active: int | None = None
    region: str = ""
    card: int | None = None
    items: list[Item] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs (S1 …) der dargestellten Angaben")
    transition: Literal["auto", "push", "zoom", "wipe", "fade"] = "auto"


# Schema für die KI: alle Felder verpflichtend, nur Text/Ganzzahl, keine Typ-Unionen – die API begrenzt optionale Felder
# (24) und Unionen (16). Leere Werte bedeuten „nicht genutzt“; `from_llm` wandelt in das interne Format (Beat) um.
class LItem(BaseModel):
    label: str
    value: str = Field(description="Zahl wie im Material oder leer")
    shown: str
    text: str


class LBeat(BaseModel):
    part: str = Field(description="hook, seg0, seg1 … oder outro")
    at: str = Field(description="1–4 Wörter WÖRTLICH aus dem gesprochenen Text dieses Abschnitts")
    block: Literal["kinetic", "number", "bars", "line", "donut", "icons", "parliament", "steps", "timeline", "quote",
                   "headlines", "map", "versus", "bubbles", "coverage", "card", "verdict"]
    title: str = Field(description="kurze Überschrift im Bild oder leer")
    text: str
    value: str
    label: str
    by: str
    total: str = Field(description="Zahl oder leer")
    needed: str = Field(description="Zahl oder leer")
    active: int = Field(description="1-basiert, 0 = keiner")
    region: str
    card: int = Field(description="Nummer der Faktenkarte, 0 = keine")
    items: list[LItem]
    refs: list[str]
    transition: Literal["auto", "push", "zoom", "wipe", "fade"]


class StoryboardOut(BaseModel):
    beats: list[LBeat]


def from_llm(b: dict) -> dict:
    """KI-Ausgabe (nur Text) → internes Format mit Zahlen; leere Felder entfallen."""
    out = dict(b)
    for k in ("total", "needed"):
        out[k] = first_number(str(out.get(k) or ""))
    out["active"] = out.get("active") or None
    out["card"] = out.get("card") or None
    items = []
    for it in out.get("items") or []:
        it = dict(it)
        it["value"] = first_number(str(it.get("value") or ""))
        items.append(it)
    out["items"] = items
    return out



SYSTEM = """Du bist Regisseur:in für kurze, sachliche Erklärvideos über Nachrichten. Du bekommst das fertige Sprechskript (Abschnitte mit Text) und das Material.
Lege fest, welche Grafik oder Animation wann im Bild erscheint. Gerendert wird automatisch aus Bausteinen – du wählst nur Bausteine und ihre Daten.

Bausteine:
{blocks}

Regeln:
- Takt: etwa alle 3–5 Sekunden ein neuer Baustein (Sprechtempo ≈ 2,4 Wörter/Sekunde), insgesamt etwa {n_beats}. Lange Abschnitte bekommen mehrere Bausteine.
- Abwechslung: nicht zweimal hintereinander derselbe Baustein; Grafiken dort, wo sie etwas erklären (Zahlen, Verläufe, Anteile, Abläufe, Orte, Gegenpositionen), „kinetic“ für Kernaussagen dazwischen.
- „at“ muss wörtlich im gesprochenen Text des Abschnitts stehen – dort, wo das Gezeigte gesagt wird.
- Alle Zahlen, Daten, Zitate und Namen nur aus dem Material – nichts erfinden, nicht umrechnen, keine Schätzungen. Werte in Grafiken genau wie im Material.
- Neutral: keine Wertung, keine dramatisierenden Titel; Behauptungen und Meinungen nur mit Urheber („quote“, „versus“). NICHT belegte Aussagen nie zeigen.
- refs: die Quellen-IDs der gezeigten Angaben (außer bei „kinetic“, „card“, „coverage“, „verdict“) – meist die Quellen des Abschnitts, in dem der Baustein steht. Ohne refs wird der Baustein verworfen.
- Der Einstieg (hook) zeigt automatisch die Titelszene; dort höchstens ein Baustein. Faktenkarten (Liste unten) kannst du mit „card“ einsetzen.
- transition: meist „auto“; „zoom“ für Hervorhebungen, „wipe“ für Themenwechsel.
- Schreibe auf Deutsch."""


def prompts(r: dict, kind: str) -> tuple[str, str]:
    parts = parts_of(r)
    words = sum(len(p.text.split()) for p in parts)
    n_beats = max(6, min(24, round(words / 2.4 / 4)))
    blocks = {k: v for k, v in BLOCKS.items() if not (k == "coverage" and kind != "story") and not (k == "verdict" and not r.get("verdict"))}
    system = SYSTEM.format(blocks="\n".join(f"- {k}: {v}" for k, v in blocks.items()), n_beats=n_beats)
    segs = r.get("segments") or []

    def refs_of(key: str) -> str:
        if key.startswith("seg") and int(key[3:]) < len(segs) and segs[int(key[3:])].get("refs"):
            return " (Quellen: " + ", ".join(segs[int(key[3:])]["refs"]) + ")"
        return ""

    script = "\n".join(f"[{p.key}]{refs_of(p.key)} {p.text}" for p in parts)
    cards = "\n".join(f"Karte {i + 1}{' (Quellen: ' + ', '.join(c['refs']) + ')' if c.get('refs') else ''}: "
                      f"{c.get('big', '') + ' – ' if c.get('big') else ''}{c.get('text', '')}" for i, c in enumerate(r.get("cards") or []))
    srcs = "\n".join(f"{k}: {v.get('name')} – {v.get('title') or ''}" for k, v in (r.get("sources") or {}).items())
    material = r.get("material") or f"Material: (nur Skript und Karten; Quellen:)\n{srcs}"
    user = f"Sprechskript (je Abschnitt die Quellen-IDs seiner Aussagen):\n{script}\n\nFaktenkarten:\n{cards or '(keine)'}\n\n{material}"
    return system, user


# ---------------------------------------------------------------- Prüfen
_NUMTOK = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?(?:\.\d+)?")


def _num(tok: str) -> float | None:
    t = tok.strip()
    try:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", t):
            return float(t.replace(".", "").replace(",", "."))
        if "," in t:
            return float(t.replace(",", "."))
        return float(t)
    except ValueError:
        return None


def first_number(text: str) -> float | None:
    m = _NUMTOK.search(text or "")
    return _num(m.group(0)) if m else None


def numbers_in(text: str) -> set[float]:
    out = set()
    for m in _NUMTOK.finditer(text or ""):
        v = _num(m.group(0))
        if v is not None:
            out.add(round(v, 4))
    return out


def _known(v: float | None, pool: set[float]) -> bool:
    if v is None:
        return False
    return any(abs(v - p) <= max(1e-6, abs(p) * 0.001) for p in pool)


def _norm(s: str) -> str:
    s = re.sub(r"[„“\"”'‚‘»«]", "", (s or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def _plain(s: str) -> str:
    """Ohne Satzzeichen (für den Vergleich von Kernsätzen mit dem gesprochenen Text)."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%€-]", " ", _norm(s))).strip()


def in_text(needle: str, hay: str, ratio: float = 0.9) -> bool:
    """Steht die Wortgruppe (fast) wörtlich im Text? (Anführungszeichen/Leerraum egal, kleine Abweichungen erlaubt)"""
    n, h = _norm(needle), _norm(hay)
    if not n:
        return False
    if n in h:
        return True
    if len(n) < 20:
        return False
    sm = SequenceMatcher(None, h, n, autojunk=False)
    m = sm.find_longest_match(0, len(h), 0, len(n))
    return m.size / len(n) >= ratio


def anchor_index(words: list[str], at: str) -> int | None:
    """Index des ersten Worts der Wortgruppe „at“ in der Wortliste eines Abschnitts."""
    target = [_norm(w).strip(".,;:!?()–-") for w in (at or "").split()]
    target = [w for w in target if w]
    if not target:
        return None
    clean = [_norm(w).strip(".,;:!?()–-") for w in words]
    for i in range(len(clean) - len(target) + 1):
        if clean[i:i + len(target)] == target:
            return i
    for i, w in enumerate(clean):  # nur das erste Wort
        if w == target[0]:
            return i
    return None


def validate(r: dict, beats: list[dict], kind: str, coverage: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Bausteine prüfen und bereinigen → (gültige Bausteine, verworfene mit Grund)."""
    parts = {p.key: p for p in parts_of(r)}
    sources = r.get("sources") or {}
    material = r.get("material") or ""
    script_all = " ".join(p.text for p in parts.values())
    cards_txt = " ".join(f"{c.get('text', '')} {c.get('big', '')} " + " ".join(f"{b.get('shown', '')} {b.get('value', '')}" for b in c.get("bars") or [])
                         for c in r.get("cards") or [])
    pool = numbers_in(material) | numbers_in(script_all) | numbers_in(cards_txt)
    bubble_names = set(re.findall(r"- (?:Darstellung|Sicht) ([^:(]+?)[:(]", material))
    ok, dropped = [], []

    def drop(b: dict, why: str) -> None:
        dropped.append({"block": b.get("block"), "part": b.get("part"), "at": b.get("at"), "reason": why})

    for b in beats:
        b = {k: v for k, v in b.items() if v not in (None, "", [])}
        b.setdefault("items", [])
        b.setdefault("refs", [])
        blk = b.get("block")
        p = parts.get(b.get("part", ""))
        if p is None:
            drop(b, "unbekannter Abschnitt")
            continue
        idx = anchor_index(p.text.split(), b.get("at", ""))
        if idx is None:
            drop(b, "Ankerwort nicht im gesprochenen Text")
            continue
        b["word"] = idx
        b["refs"] = [x for x in b["refs"] if x in sources]
        items = b["items"]
        why = None
        if blk == "kinetic":
            if not b.get("text") or _plain(b["text"]) not in _plain(p.text):
                why = "Text nicht wörtlich aus dem Abschnitt"
        elif blk == "number":
            vals = numbers_in(b.get("value", ""))
            if not vals or not all(_known(v, pool) for v in vals):
                why = "Zahl nicht im Material"
        elif blk in ("bars", "line"):
            items = [it for it in items if it.get("label") and it.get("value") is not None]
            need = 3 if blk == "line" else 2
            if len(items) < need:
                why = "zu wenige Werte"
            elif not all(_known(float(it["value"]), pool) for it in items):
                why = "Wert nicht im Material"
            b["items"] = items[:10 if blk == "line" else 5]
        elif blk == "donut":
            v = first_number(b.get("value", ""))
            if v is None or not 0 <= v <= 100 or not _known(v, pool):
                why = "Anteil nicht im Material"
        elif blk == "icons":
            x, y = first_number(b.get("value", "")), b.get("total")
            if x is None or y is None or not (0 < x <= y) or not _known(x, pool) or not _known(float(y), pool):
                why = "Zahlen nicht im Material"
        elif blk == "parliament":
            items = [it for it in items if it.get("label") and it.get("value") is not None and it["value"] > 0]
            tot = b.get("total")
            if not items or tot is None or sum(it["value"] for it in items) > tot or tot > 800:
                why = "Sitzzahlen unvollständig"
            elif not all(_known(float(it["value"]), pool) for it in items) or not _known(float(tot), pool) or \
                    (b.get("needed") is not None and not _known(float(b["needed"]), pool)):
                why = "Sitzzahl nicht im Material"
            b["items"] = items[:8]
        elif blk == "steps":
            items = [it for it in items if it.get("label")][:5]
            if len(items) < 2:
                why = "zu wenige Schritte"
            b["items"] = items
        elif blk == "timeline":
            items = [it for it in items if it.get("label") and it.get("text")][:5]
            if len(items) < 2:
                why = "zu wenige Einträge"
            elif not all(any(_known(v, pool) for v in numbers_in(it["label"])) or in_text(it["label"], material) for it in items):
                why = "Datum nicht im Material"
            b["items"] = items
        elif blk == "quote":
            if not b.get("text") or not b.get("by") or not in_text(b["text"], material, 0.9):
                why = "Zitat nicht wörtlich im Material"
        elif blk == "headlines":
            refs = [x for x in b["refs"] if sources[x].get("title")][:4]
            if len(refs) < 1:
                why = "keine Quelle mit Überschrift"
            b["refs"] = refs
        elif blk == "map":
            asked = b.get("region", "")
            hit = geo.find(asked)
            if not hit:
                why = "Region unbekannt"
            elif not any(_norm(x) in _norm(material + " " + script_all) for x in (asked, hit[1])):
                why = "Region nicht im Material"  # sonst wäre die Karte eine eigene Behauptung
            else:
                b["region"] = hit[1]
        elif blk == "versus":
            items = [it for it in items if it.get("label") and it.get("text")][:2]
            if len(items) != 2:
                why = "genau zwei Seiten nötig"
            b["items"] = items
        elif blk == "bubbles":
            items = [it for it in items if it.get("label") and it.get("text")][:4]
            items = [it for it in items if any(_norm(it["label"]) == _norm(n) for n in bubble_names)] if bubble_names else []
            if len(items) < 2:
                why = "keine Darstellung der Medienlager im Material"
            b["items"] = items
        elif blk == "coverage":
            if kind != "story" or not coverage:
                why = "nur bei Storys mit Abdeckungsdaten"
            else:
                b["items"] = coverage
        elif blk == "card":
            if not isinstance(b.get("card"), int) or not 1 <= b["card"] <= len(r.get("cards") or []):
                why = "Karte gibt es nicht"
        elif blk == "verdict":
            if not r.get("verdict"):
                why = "kein Faktencheck"
        else:
            why = "unbekannter Baustein"
        if blk in NUMERIC | TEXTUAL | {"quote", "headlines"} and not b["refs"] and blk != "headlines":
            why = why or "ohne Quelle"
        if why:
            drop(b, why)
            continue
        b.setdefault("transition", "auto")
        ok.append(b)
    # je Abschnitt nach Ankerwort sortieren; zwei Bausteine am selben Wort → der spätere fällt weg
    order = {k: i for i, k in enumerate(parts)}
    ok.sort(key=lambda x: (order[x["part"]], x["word"]))
    out = []
    for b in ok:
        if out and out[-1]["part"] == b["part"] and out[-1]["word"] == b["word"]:
            drop(b, "gleicher Zeitpunkt wie der vorige Baustein")
            continue
        out.append(b)
    return out, dropped


def statement(b: dict) -> str | None:
    """Prüfbare Aussage eines Bausteins (für die Belegprüfung) – nur Textbausteine, Zahlen prüft schon `validate`."""
    blk = b.get("block")
    items = b.get("items") or []
    if blk == "timeline":
        return "; ".join(f"{it.get('label')}: {it.get('text')}" for it in items)
    if blk == "steps":
        return "Ablauf: " + " → ".join(it.get("label", "") for it in items)
    if blk == "versus":
        return " / ".join(f"{it.get('label')}: {it.get('text')}" for it in items)
    if blk == "bubbles":
        return "; ".join(f"Darstellung in {it.get('label')}: {it.get('text')}" for it in items)
    return None


async def coverage_rows(s, kind: str, ref_id: int) -> list[dict] | None:
    """Abdeckung je Medien-Bubble (Anzahl berichtender Quellen) – nur für Storys, Daten aus der Datenbank."""
    if kind != "story":
        return None
    from sqlalchemy import select

    from app.db.models import Bubble, StoryBubbleCoverage

    cov = {c.bubble_id: c for c in (await s.scalars(select(StoryBubbleCoverage).where(StoryBubbleCoverage.story_id == ref_id))).all()}
    rows = []
    for b in (await s.scalars(select(Bubble).order_by(Bubble.sort))).all():
        n = cov[b.id].source_count if b.id in cov else 0
        rows.append({"label": b.name, "value": float(n), "shown": f"{n} Quelle{'n' if n != 1 else ''}" if n else "keine"})
    return rows if any(r["value"] for r in rows) else None


def finalize(r: dict, beats: list[dict], dropped: list[dict], model: str | None, cost: float) -> dict:
    return {"beats": beats, "dropped": dropped, "model": model, "cost_eur": round(cost, 4),
            "created": datetime.now(UTC).isoformat(timespec="seconds")}

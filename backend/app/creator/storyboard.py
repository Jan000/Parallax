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
DEFAULT_OUTPUT = 5000  # beide Stufen zusammen (Kostenangebot)

BLOCKS: dict[str, str] = {
    "kinetic": "Schlüsselsatz groß als bewegte Schrift. text = 2–8 Wörter WÖRTLICH aus dem gesprochenen Abschnitt, eine sinnvolle Wortgruppe (nicht mit „ist“, „und“, „der“ … enden).",
    "number": "Eine Zahl rollt groß ein und landet mit Strahlenkranz. value = Zahl genau wie im Material (z. B. „11.334“, „24,7 %“), label = was sie bedeutet (max. 60 Zeichen).",
    "compare": "Zwei bis drei Werte gleicher Einheit als wachsende Säulen; der Abstand zum größten wird als Fläche gezeigt. items = 2–3 × {label, value, shown}; label = kurze Unterzeile (optional).",
    "bars": "Balkenvergleich gleicher Einheit (3–6 Werte). items = {label, value (Zahl), shown (Anzeige mit Einheit)}.",
    "line": "Verlauf über die Zeit, Linie zeichnet sich, Höchstwert in Sprechblase. items = 3–10 × {label (Jahr/Datum), value, shown}, chronologisch; title = was gemessen wird.",
    "donut": "Anteil als Ring, der sich füllt. value = Prozentzahl wie im Material (0–100), label = Anteil woran.",
    "icons": "„X von Y“ als Figurenraster. value = X, total = Y (ganze Zahlen aus dem Material), label = was gezählt wird.",
    "parliament": "Sitze/Stimmen im Halbkreis mit Mehrheitslinie. items = ALLE Gruppen aus dem Material {label, value (Sitze/Stimmen)} mit ihrem offiziellen Kurznamen (z. B. „CDU“, „SPD“, „Grüne“, „AfD“, „Linke“, „BSW“), total = Gesamtzahl, needed = nötige Mehrheit (optional). Reihenfolge und Farben setzt das Video selbst (reale Sitzordnung und Parteifarben).",
    "steps": "Ablauf in Stationen (Verfahren, Wahlgänge, Fristen). items = 2–5 × {label (max. 45 Zeichen)}, active = aktuelle Station (1-basiert, 0 = keine).",
    "timeline": "Zeitachse. items = 2–6 × {label (Datum wie im Material), text (max. 70 Zeichen)}, chronologisch.",
    "people": "Beteiligte Personen (Kandidat:innen, Gesprächspartner, Autor:innen). items = 2–6 × {label (Name), text (Funktion/Partei/Rolle, max. 50 Zeichen)}.",
    "quote": "Zitat mit Textmarker. text = WÖRTLICH aus dem Material (max. 200 Zeichen), by = „Name, Funktion/Partei“, mark = 2–6 Wörter daraus zum Anstreichen (optional).",
    "highlight": "Artikelausschnitt mit Textmarker (Zeitungsseite gleitet ins Bild). refs = genau 1 Quelle; text = 1–2 Sätze WÖRTLICH aus dem Material dieser Quelle (max. 220 Zeichen); mark = 2–8 Wörter daraus.",
    "headlines": "Schlagzeilen-Einspieler: Ausschnitte fallen auf einen Stapel. refs = 2–4 Quellen-IDs; Überschriften und Medien kommen aus der Datenbank.",
    "map": "Karte mit Kameraflug. region = Land oder Bundesland (deutscher Name), label = kurzer Bezug (max. 50 Zeichen); items = weitere Regionen nacheinander {label (Region), text (Bezug)} (optional, max. 3).",
    "versus": "Gegenüberstellung zweier Positionen/Werte im geteilten Bild. items = genau 2 × {label (wer/was), text (max. 90 Zeichen)}.",
    "bubbles": "Wie Medienlager das Thema darstellen. items = 2–4 × {label (Name der Bubble wie im Material), text (max. 90 Zeichen, aus „Darstellung …“/„Sicht …“)}.",
    "coverage": "Wer berichtet? Kreise je Medien-Bubble nach Zahl der Quellen (Daten aus Parallax; nur bei Storys).",
    "card": "Eine vorhandene Faktenkarte zeigen. card = Nummer der Karte.",
    "photo": "Echtes Foto (frei lizenziert, Wikimedia Commons/Pexels) bildfüllend mit langsamer Kamerafahrt – für Orte, Gebäude, Institutionen, Gegenstände und typische Szenen zum Thema. query = 2–5 konkrete Suchbegriffe für eine Bilddatenbank, am besten Englisch (z. B. „Reichstag building Berlin“, „wind turbines North Sea“, „Bundesverfassungsgericht Karlsruhe“); label = sachliche Bildunterschrift, nur was sicher zu sehen ist (max. 60 Zeichen, z. B. „Reichstagsgebäude, Berlin“). Keine Personen (dafür „portrait“), keine Symbolbilder, die etwas unterstellen.",
    "portrait": "Eine Person mit echtem Foto (aus Wikidata), ausgeschnitten im Collage-Stil, mit Name und Funktion. label = voller Name genau wie im Material, text = Funktion/Partei/Rolle (max. 50 Zeichen). Beim ersten Auftreten einer wichtigen Person.",
    "verdict": "Urteil der Behauptungsprüfung (nur bei Faktenchecks).",
}
BLOCK_LABELS = {"kinetic": "Kernsatz", "number": "Große Zahl", "compare": "Vergleich", "bars": "Balken", "line": "Verlauf", "donut": "Anteil",
                "icons": "X von Y", "parliament": "Sitzverteilung", "steps": "Ablauf", "timeline": "Zeitachse", "people": "Personen",
                "quote": "Zitat", "highlight": "Textstelle", "headlines": "Schlagzeilen", "map": "Karte", "versus": "Gegenüberstellung",
                "bubbles": "Medienlager", "coverage": "Wer berichtet?", "card": "Faktenkarte", "verdict": "Urteil",
                "photo": "Foto", "portrait": "Porträt"}
BlockName = Literal["kinetic", "number", "compare", "bars", "line", "donut", "icons", "parliament", "steps", "timeline", "people", "quote",
                    "highlight", "headlines", "map", "versus", "bubbles", "coverage", "card", "verdict", "photo", "portrait"]
NUMERIC = {"number", "compare", "bars", "line", "donut", "icons", "parliament"}
TEXTUAL = {"timeline", "steps", "versus", "bubbles", "people", "portrait"}  # Textaussagen → Belegprüfung
TRANSITIONS = ("auto", "push", "zoom", "wipe", "fade", "iris", "slide", "split")
Transition = Literal["auto", "push", "zoom", "wipe", "fade", "iris", "slide", "split"]
# Zweite Stufe: je Familie ein eigener Aufruf mit eigenem Schema (die API begrenzt Schemas: 24 optionale Felder,
# 16 Typ-Unionen – ein gemeinsames Schema für alle Bausteine wäre zu groß bzw. zu ungenau)
FAMILIES = {"zahlen": NUMERIC, "texte": {"kinetic", "steps", "timeline", "people", "quote", "highlight", "versus", "bubbles", "portrait"},
            "orte": {"map"}, "bilder": {"photo"}}
DETAIL_CHUNK = 24  # Einstellungen je Ausgestaltungs-Aufruf (lange Videos: mehrere Aufrufe je Familie)
PLAN_CHUNK_WORDS = 420  # lange Videos: Schnittplan je Abschnitt von ~3 Minuten (parallel)
NO_DETAIL = {"headlines", "coverage", "card", "verdict"}


class Item(BaseModel):
    label: str = ""
    value: float | None = None
    shown: str = ""
    text: str = ""
    image: dict | None = None  # Personenfoto (creator/images.py), vom Server gesetzt


class Beat(BaseModel):
    part: str = Field(description="Abschnitt: hook, seg0, seg1 … oder outro")
    at: str = Field(description="1–4 Wörter WÖRTLICH aus dem gesprochenen Text dieses Abschnitts, ab denen der Baustein erscheint")
    block: BlockName
    title: str = Field("", description="Optionale kurze Überschrift im Bild (max. 50 Zeichen)")
    text: str = ""
    value: str = ""
    label: str = ""
    by: str = ""
    mark: str = ""
    total: float | None = None
    needed: float | None = None
    active: int | None = None
    region: str = ""
    card: int | None = None
    items: list[Item] = Field(default_factory=list)
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs (S1 …) der dargestellten Angaben")
    transition: Transition = "auto"
    query: str = ""  # photo: Suchbegriffe
    intent: str = ""  # Absicht aus dem Schnittplan (für die Bildauswahl)
    image: dict | None = None  # Foto (creator/images.py), vom Server gesetzt


# ---- Stufe 1: Schnittplan (schlankes Schema)
class Shot(BaseModel):
    part: str = Field(description="hook, seg0, seg1 … oder outro")
    at: str = Field(description="1–4 Wörter WÖRTLICH aus dem gesprochenen Text dieses Abschnitts")
    block: BlockName
    intent: str = Field(description="Was genau zu sehen ist: konkrete Zahlen/Namen/Aussage aus dem Material (1 Satz)")
    refs: list[str]
    card: int = Field(description="Nummer der Faktenkarte bei block=card, sonst 0")
    transition: Transition


class PlanOut(BaseModel):
    shots: list[Shot]


# ---- Stufe 2: Ausgestaltung je Familie (alle Felder Pflicht, leer = nicht genutzt)
class NItem(BaseModel):
    label: str
    value: str = Field(description="Zahl wie im Material")
    shown: str = Field(description="Anzeige mit Einheit, z. B. „24,7 %“")


class NumDetail(BaseModel):
    i: int = Field(description="Nummer der Einstellung")
    title: str
    value: str
    label: str
    total: str = Field(description="Zahl oder leer")
    needed: str = Field(description="Zahl oder leer")
    items: list[NItem]
    refs: list[str]


class TItem(BaseModel):
    label: str
    text: str


class TextDetail(BaseModel):
    i: int = Field(description="Nummer der Einstellung")
    title: str
    label: str = Field(description="portrait: voller Name der Person wie im Material; sonst leer")
    text: str
    by: str
    mark: str
    active: int = Field(description="1-basiert, 0 = keiner")
    items: list[TItem]
    refs: list[str]


class MapDetail(BaseModel):
    i: int = Field(description="Nummer der Einstellung")
    region: str
    label: str
    items: list[TItem]
    refs: list[str]


class NumOut(BaseModel):
    details: list[NumDetail]


class TextOut(BaseModel):
    details: list[TextDetail]


class MapOut(BaseModel):
    details: list[MapDetail]


class PhotoDetail(BaseModel):
    i: int = Field(description="Nummer der Einstellung")
    query: str = Field(description="2–5 Suchbegriffe, am besten Englisch")
    label: str = Field(description="Sachliche Bildunterschrift, max. 60 Zeichen")


class PhotoOut(BaseModel):
    details: list[PhotoDetail]


FAMILY_SCHEMA = {"zahlen": NumOut, "texte": TextOut, "orte": MapOut, "bilder": PhotoOut}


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
        it["value"] = first_number(str(it.get("value") or "")) if "value" in it else None
        items.append(it)
    out["items"] = items
    return out


SYSTEM = """Du bist Regisseur:in für kurze, sachliche Erklärvideos über Nachrichten. Du bekommst das fertige Sprechskript (Abschnitte mit Text), Faktenkarten und das Material.
Das Video wird automatisch aus animierten Bausteinen gerendert – du wählst nur Bausteine und ihre Daten, kein Code.

Bausteine:
{blocks}

Grundregeln:
- Alle Zahlen, Daten, Zitate und Namen nur aus dem Material – nichts erfinden, nicht umrechnen, keine Schätzungen, keine Differenzen bilden. Werte genau wie im Material.
- Neutral: keine Wertung, keine dramatisierenden Titel; Behauptungen und Meinungen nur mit Urheber („quote“, „highlight“, „versus“). NICHT belegte Aussagen nie zeigen.
- refs: die Quellen-IDs der gezeigten Angaben (außer bei „kinetic“, „card“, „coverage“, „verdict“), meist die des Abschnitts. Ohne refs wird der Baustein verworfen.
- Schreibe auf Deutsch."""

PLAN_TASK = """AUFGABE: Schnittplan.
Lege fest, welcher Baustein wann erscheint. Nur die Auswahl – die Daten füllt ein zweiter Schritt aus, beschreibe sie in „intent“ konkret (welche Zahlen/Namen/Aussage, aus welcher Quelle).

- Takt: etwa alle 3–4 Sekunden ein neuer Baustein (Sprechtempo ≈ 2,4 Wörter/Sekunde), insgesamt etwa {n_beats}. Jeder Abschnitt außer dem Einstieg bekommt mindestens einen Baustein, lange Abschnitte mehrere.
- Der Einstieg (hook) zeigt zuerst die Titelszene; der erste Baustein frühestens ab dem 5. Wort. Kurzer Einstieg (1–2 Sätze): höchstens ein Baustein; langer Einstieg (Szene, Leitfragen): wie jeder andere Abschnitt alle 3–4 Sekunden ein Baustein, gern mit Foto und Porträt.
- Abwechslung: nicht zweimal hintereinander derselbe Baustein; möglichst viele verschiedene Bausteine. Grafiken dort, wo sie etwas erklären (Zahlen, Vergleiche, Verläufe, Anteile, Abläufe, Orte, Personen, Gegenpositionen), Schlagzeilen/Textstellen als Beleg, „kinetic“ für Kernaussagen dazwischen.
- „card“ (Textkarte) nur, wenn kein Grafik-Baustein passt – Grafiken, Personen, Schlagzeilen und Textstellen sind anschaulicher.
- Echte Bilder machen das Video lebendig: jede wichtige Person beim ersten Auftreten als „portrait“ (bei mehreren Beteiligten gleichzeitig „people“); dazu etwa alle 15–25 Sekunden ein „photo“ für Orte, Gebäude, Institutionen oder typische Szenen, über die gerade gesprochen wird (gut nach Themenwechseln und am Kapitelanfang). Personen nur, wenn sie im Material genannt sind; jede Person gleich behandeln.
- Im Wechsel denken: Foto → Grafik → Kernsatz/Zitat → Foto … wie in einer guten Dokumentation; nie mehr als zwei reine Textbausteine hintereinander.{scope}
- Wählt ein Baustein Zahlen, müssen sie im Material stehen; ohne passende Zahlen lieber „kinetic“, „people“, „steps“ oder „headlines“.
- „at“ muss wörtlich im gesprochenen Text des Abschnitts stehen – dort, wo das Gezeigte gesagt wird. Zwei Bausteine nie am selben Wort.
- transition: meist „auto“ (passend zum Baustein); „zoom“ für Hervorhebungen, „wipe“ oder „split“ für Themenwechsel."""

DETAIL_TASK = """AUFGABE: Ausgestaltung der Bausteine „{family}“.
Der Schnittplan steht schon. Fülle für JEDE der folgenden Einstellungen (Nummer i) die Daten des Bausteins aus – genau wie in „intent“ beschrieben, aber nur mit Angaben, die wörtlich bzw. als Zahl im Material stehen. Felder, die der Baustein nicht nutzt, bleiben leer ("" bzw. 0 bzw. []).

Bausteine dieser Familie im Detail:
{blocks}

Einstellungen:
{shots}"""


def _n_beats(r: dict, keys: list[str] | None = None) -> int:
    words = sum(len(p.text.split()) for p in parts_of(r) if keys is None or p.key in keys)
    return max(4 if keys else 6, min(40, round(words / 2.4 / 3.5)))


def chunks(r: dict) -> list[list[str]]:
    """Abschnitte (hook, seg0 …, outro) in Gruppen von ~PLAN_CHUNK_WORDS Wörtern – lange Videos werden abschnittsweise geplant.
    Kapitelgrenzen sind bevorzugte Schnitte."""
    parts = parts_of(r)
    segs = r.get("segments") or []
    out: list[list[str]] = [[]]
    n = 0
    for p in parts:
        ch_start = p.key.startswith("seg") and int(p.key[3:]) > 0 and segs[int(p.key[3:])].get("chapter") != segs[int(p.key[3:]) - 1].get("chapter")
        w = len(p.text.split())
        if out[-1] and (n + w > PLAN_CHUNK_WORDS * 1.3 or (ch_start and n > PLAN_CHUNK_WORDS * 0.6)):
            out.append([])
            n = 0
        out[-1].append(p.key)
        n += w
    return [c for c in out if c]


def _blocks_for(r: dict, kind: str, only: set[str] | None = None) -> str:
    return "\n".join(f"- {k}: {v}" for k, v in BLOCKS.items()
                     if not (k == "coverage" and kind != "story") and not (k == "verdict" and not r.get("verdict")) and (only is None or k in only))


def prompts(r: dict, kind: str) -> tuple[str, str]:
    """→ (System, gemeinsames Material). Beides ist in allen Aufrufen gleich und wird gecacht."""
    parts = parts_of(r)
    system = SYSTEM.format(blocks=_blocks_for(r, kind))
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
    shared = f"Sprechskript (je Abschnitt die Quellen-IDs seiner Aussagen):\n{script}\n\nFaktenkarten:\n{cards or '(keine)'}\n\n{material}"
    return system, shared


def plan_task(r: dict, keys: list[str] | None = None) -> str:
    scope = ""
    if keys:
        scope = (f"\n- NUR die Abschnitte {keys[0]} bis {keys[-1]} planen (andere Teile plant ein anderer Schritt); "
                 + ("" if keys[0] == "hook" else "Titelszene und Einstieg gehören nicht dazu. ")
                 + "Personen, die schon vorher als „portrait“ vorkamen, nicht erneut zeigen, außer nach langer Pause.")
    return PLAN_TASK.format(n_beats=_n_beats(r, keys), scope=scope)


def detail_task(r: dict, kind: str, family: str, shots: list[tuple[int, dict]]) -> str:
    lines = "\n".join(f"#{i} [{sh['part']}] {sh['block']} bei „{sh['at']}“ – {sh.get('intent', '')}"
                      f"{' (Quellen: ' + ', '.join(sh['refs']) + ')' if sh.get('refs') else ''}" for i, sh in shots)
    blocks = {sh["block"] for _i, sh in shots}
    return DETAIL_TASK.format(family=family, blocks=_blocks_for(r, kind, blocks), shots=lines)


def merge(shots: list[dict], details: dict[int, dict]) -> tuple[list[dict], list[dict]]:
    """Schnittplan + Ausgestaltung → Bausteine (internes Format) und fehlende (mit Grund)."""
    out, missing = [], []
    for i, sh in enumerate(shots):
        base = {"part": sh["part"], "at": sh["at"], "block": sh["block"], "refs": sh.get("refs") or [], "transition": sh.get("transition", "auto"),
                "intent": sh.get("intent", "")}
        if sh["block"] == "card":
            base["card"] = sh.get("card") or None
        if sh["block"] in NO_DETAIL:
            out.append(base)
            continue
        d = details.get(i)
        if d is None:
            missing.append({"block": sh["block"], "part": sh["part"], "at": sh["at"], "reason": "nicht ausgestaltet"})
            continue
        d = {k: v for k, v in d.items() if k != "i"}
        if not d.get("refs"):
            d.pop("refs", None)
        out.append(from_llm({**base, **d}))
    return out, missing


async def make(s, cfg, r: dict, kind: str, ref_id: int, model: str | None, budget_mode: str):
    """Zweistufige KI-Regie: 1. Schnittplan (lange Videos abschnittsweise parallel), 2. Ausgestaltung je Familie in Häppchen
    (parallel, gemeinsamer Cache für Material). → (Bausteine im internen Format, fehlende, Modell, Kosten in €) oder wirft
    RuntimeError(status, detail)."""
    import asyncio

    from app.db.session import SessionLocal
    from app.llm.client import structured_call

    system, shared = prompts(r, kind)
    groups = chunks(r)
    long = len(groups) > 1

    async def plan(keys: list[str] | None, first: bool):
        if first:
            return await structured_call(s, cfg, system=system, user=plan_task(r, keys), cache_prefix=shared, schema=PlanOut, purpose=PURPOSE,
                                         ref_id=ref_id, model=model, max_tokens=MAX_TOKENS, expected_output_tokens=2500, budget_mode=budget_mode)
        async with SessionLocal() as s2:
            res2 = await structured_call(s2, cfg, system=system, user=plan_task(r, keys), cache_prefix=shared, schema=PlanOut, purpose=PURPOSE,
                                         ref_id=ref_id, model=used, max_tokens=MAX_TOKENS, expected_output_tokens=2500, budget_mode="ignore")
            await s2.commit()
            return res2

    # erster Abschnitt allein (legt das Modell fest und schreibt den Cache), die übrigen danach parallel
    res = await plan(groups[0] if long else None, True)
    if res.status != "ok" or not res.parsed:
        raise RuntimeError(res.status, res.detail)
    used = res.model
    cost = float(res.cost_eur or 0)
    shots = [sh.model_dump() for sh in res.parsed.shots if not long or sh.part in groups[0]]
    if long:
        for keys, r2 in zip(groups[1:], await asyncio.gather(*(plan(g, False) for g in groups[1:]))):
            cost += float(r2.cost_eur or 0)
            if r2.status == "ok" and r2.parsed:
                shots += [sh.model_dump() for sh in r2.parsed.shots if sh.part in keys]
    jobs = []
    for fam, members in FAMILIES.items():
        sel = [(i, sh) for i, sh in enumerate(shots) if sh["block"] in members]
        for k in range(0, len(sel), DETAIL_CHUNK):
            jobs.append((fam, sel[k:k + DETAIL_CHUNK]))

    async def run(fam: str, sel):
        async with SessionLocal() as s2:
            out = await structured_call(s2, cfg, system=system, user=detail_task(r, kind, fam, sel), cache_prefix=shared,
                                        schema=FAMILY_SCHEMA[fam], purpose=PURPOSE, ref_id=ref_id, model=used, max_tokens=MAX_TOKENS,
                                        expected_output_tokens=300 * len(sel) + 400, budget_mode=budget_mode)
            await s2.commit()
            return fam, sel, out

    details: dict[int, dict] = {}
    # je Familie zuerst ein Aufruf (schreibt den Cache für ihr Schema), weitere Häppchen derselben Familie danach (lesen ihn)
    firsts, rest, seen = [], [], set()
    for fam, sel in jobs:
        (rest if fam in seen else firsts).append((fam, sel))
        seen.add(fam)
    outs = list(await asyncio.gather(*(run(f, sel) for f, sel in firsts)))
    outs += await asyncio.gather(*(run(f, sel) for f, sel in rest))
    for _fam, sel, r2 in outs:
        cost += float(r2.cost_eur or 0)
        if r2.status == "ok" and r2.parsed:
            allowed = {i for i, _sh in sel}
            for d in r2.parsed.details:
                if d.i in allowed:
                    details[d.i] = d.model_dump()
    beats, missing = merge(shots, details)
    return beats, missing, used, cost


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


def _near(label: str, value: float, text: str) -> bool:
    """Stehen Bezeichnung und Zahl im selben Satz bzw. in derselben Zeile des Materials?"""
    lab = _norm(label)
    for chunk in re.split(r"\n|(?<=[.!?])\s+", text or ""):
        if lab and lab in _norm(chunk) and _known(value, numbers_in(chunk)):
            return True
    return False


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


_TRAIL = {"der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "und", "oder", "aber", "ist", "sind", "war",
          "wird", "werden", "hat", "haben", "am", "im", "in", "an", "auf", "zu", "zum", "zur", "mit", "von", "vom", "für", "bei", "aus",
          "als", "es", "sich", "dass", "wie", "noch", "auch", "so"}


def trim_phrase(text: str) -> str:
    """Kernsatz ohne hängende Funktionswörter am Ende („Die Wahl am Dienstag ist“ → „Die Wahl am Dienstag“)."""
    words = (text or "").split()
    while len(words) > 2 and words[-1].lower().strip(".,;:!?–-") in _TRAIL:
        words.pop()
    return " ".join(words)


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
            b["text"] = trim_phrase(b.get("text", ""))
            if not b.get("text") or _plain(b["text"]) not in _plain(p.text):
                why = "Text nicht wörtlich aus dem Abschnitt"
        elif blk == "number":
            vals = numbers_in(b.get("value", ""))
            if not vals or not all(_known(v, pool) for v in vals):
                why = "Zahl nicht im Material"
        elif blk == "compare":
            items = [it for it in items if it.get("label") and it.get("value") is not None][:3]
            if len(items) < 2:
                why = "zu wenige Werte"
            elif not all(_known(float(it["value"]), pool) for it in items):
                why = "Wert nicht im Material"
            b["items"] = items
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
            elif material and not all(_near(it["label"], float(it["value"]), material) for it in items):
                why = "Sitzzahl passt nicht zur Gruppe"  # Zahl steht im Material, aber nicht bei dieser Partei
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
            if b.get("mark") and _plain(b["mark"]) not in _plain(b.get("text", "")):
                b.pop("mark")
        elif blk == "highlight":
            refs = [x for x in b["refs"] if sources[x].get("title")][:1]
            b["refs"] = refs
            if not refs:
                why = "keine Quelle mit Überschrift"
            elif not b.get("text") or not in_text(b["text"], material, 0.9):
                why = "Textstelle nicht wörtlich im Material"
            if b.get("mark") and _plain(b["mark"]) not in _plain(b.get("text", "")):
                b.pop("mark")
        elif blk == "people":
            items = [it for it in items if it.get("label") and it.get("text")][:6]
            if len(items) < 1:
                why = "keine Personen"
            elif not all(in_text(it["label"], material + " " + script_all) for it in items):
                why = "Name nicht im Material"
            b["items"] = items
        elif blk == "portrait":
            name = b.get("label", "").strip()
            if not name or not in_text(name, material + " " + script_all):
                why = "Name nicht im Material"
            b["text"] = (b.get("text") or "")[:60]
        elif blk == "photo":
            label = (b.get("label") or "").strip()[:70]
            b["label"] = label
            b["query"] = (b.get("query") or label).strip()[:80]
            words = [w for w in re.findall(r"\w{4,}", label.lower())]
            hay = _norm(material + " " + script_all)
            if not label or not b["query"]:
                why = "Bildunterschrift fehlt"
            elif words and not any(w in hay for w in words):
                why = "Bildunterschrift ohne Bezug zum Material"  # sonst wäre das Foto eine eigene Aussage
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
                more = []
                for it in items[:3]:
                    h2 = geo.find(it.get("label", ""))
                    if h2 and any(_norm(x) in _norm(material + " " + script_all) for x in (it["label"], h2[1])):
                        more.append({**it, "label": h2[1]})
                b["items"] = more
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
        if blk in NUMERIC | TEXTUAL | {"quote", "headlines"} and not b["refs"] and blk not in ("headlines", "portrait"):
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
        if out and b["block"] == "kinetic" and out[-1]["block"] == "kinetic":
            drop(b, "zwei Kernsätze hintereinander")  # Abwechslung: dazwischen Bild oder Grafik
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
    if blk == "people":
        return "; ".join(f"{it.get('label')}: {it.get('text')}" for it in items)
    if blk == "portrait" and b.get("text"):
        return f"{b.get('label')}: {b.get('text')}"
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

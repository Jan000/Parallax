"""Lange Erklärvideos (ab generate.LONG_FROM Sekunden, bis 25 Minuten): Exposé → Kapitel.

1. Material: wie bei kurzen Videos (geprüfte Analyse) plus Auszüge aus den Quelltexten selbst (Artikeltexte, im Gespräch
   gelesene Seiten), damit genug Substanz für 5–20 Minuten da ist. Die Auszüge sind als ungeprüft markiert; die
   Belegprüfung (creator/check.py) prüft danach jede Aussage gegen genau diese Texte.
2. Exposé (`Outline`): Titel, Einstiegsszene, Leitfragen, Kapitel mit eigener Frage, Inhaltspunkten (mit Quellen-IDs),
   Übergang und Wortbudget, Faktenkarten, offene Punkte.
3. Kapitel: je Kapitel ein Aufruf (parallel, Material als gemeinsamer gecachter Präfix) mit dem ganzen Exposé als
   Kontext – so hält jedes Kapitel sein Wortbudget und die Übergänge passen. Kapitel 1 schreibt zusätzlich den
   Einstieg (hook), das letzte den Schluss (outro).
Ergebnis im selben Format wie kurze Videos (hook, segments, outro, cards …), Segmente zusätzlich mit „chapter“ (Index in
result.chapters). Alles Weitere (Prüfung, Storyboard, Video, Untertitel) arbeitet unverändert mit den Segmenten.
"""
from __future__ import annotations

import asyncio
import json
from decimal import Decimal

from pydantic import BaseModel, Field

from app.creator import generate as G

PURPOSE = "creator_long"
OUTLINE_MAX_TOKENS = 20000
CHAPTER_MAX_TOKENS = 16000
TOKENS_PER_WORD = 1.9  # deutsches Sprechskript inkl. JSON-Hülle und Quellen-IDs
SOURCE_CHARS_PER_SECOND = 140  # Umfang der Quelltext-Auszüge je Videosekunde (gedeckelt)
SOURCE_CHARS_MAX = 160_000


def n_chapters(seconds: int) -> int:
    return max(3, min(9, round(2 + seconds / 200)))


class ChapterPlan(BaseModel):
    title: str = Field(description="Kapiteltitel, max. 40 Zeichen, sachlich, macht neugierig (wird im Video eingeblendet)")
    question: str = Field(description="Die Frage, die dieses Kapitel beantwortet")
    points: list[str] = Field(description="Inhalte in Erzählreihenfolge, je ein Satz mit Quellen-IDs in eckigen Klammern, z. B. „Am 3. März … [S4]“")
    turn: str = Field(description="Übergang zum nächsten Kapitel: offene Frage oder Wendung (leer beim letzten Kapitel)")
    words: int = Field(description="Wortbudget dieses Kapitels")


class Outline(BaseModel):
    title: str = Field(description="Videotitel, sachlich und neugierig machend, max. 70 Zeichen")
    title_variants: list[str] = Field(description="2 alternative Titel")
    cold_open: str = Field(description="Einstiegsszene: welche konkrete Szene/Person/Zahl aus dem Material, mit Quellen-IDs")
    questions: list[str] = Field(description="1–3 Leitfragen des Videos")
    basis: str = Field(description="Ein Satz: worauf das Video beruht und was niemand sicher weiß")
    chapters: list[ChapterPlan]
    ending: str = Field(description="Schlussgedanke: Antwort auf die Leitfragen, was offen bleibt")
    cards: list[G.Card] = Field(description="4–8 Faktenkarten zu den wichtigsten belegten Aussagen")
    open_points: list[str] = Field(description="1–3 kurze Punkte: was offen, unklar oder noch nicht entschieden ist")
    caveat: str = Field(description="Was unklar/umstritten ist und im Video nicht als Tatsache dargestellt werden darf")
    hashtags: list[str] = Field(description="Bis zu 5 sachliche Hashtags ohne #-Zeichen")
    hook_variants: list[str] = Field(description="2 alternative erste Sätze mit anderem Ansatz (Frage, Zahl, Szene)")


class ChapterOut(BaseModel):
    hook: str = Field(description="Nur im ersten Kapitel: Einstieg (Szene, Leitfragen, Transparenzsatz); sonst leer")
    segments: list[G.Segment]
    outro: str = Field(description="Nur im letzten Kapitel: Schluss; sonst leer")


LONG_SYSTEM = """Du schreibst Sprechskripte für sachliche, spannend erzählte Erklärvideos über Politik und Nachrichten (YouTube, {minutes} Minuten). Das Skript wird später eingesprochen; das Video zeigt dazu Fotos, Karten, Diagramme, Zitate und Schlagzeilen.

""" + G.NEUTRAL_RULES + """

""" + G.STORYCRAFT + """

Lange Videos zusätzlich:
- Kapitel mit eigener Frage und eigenem kleinen Bogen (Frage → Antwort → neue Frage). Jedes Kapitel endet mit einem Übergang, der neugierig auf das nächste macht – aber nichts verspricht, was nicht kommt.
- Höchstens zwei offene Fragen gleichzeitig; jede wird spätestens zwei Kapitel später aufgelöst.
- Alle 60–90 Sekunden ein Wechsel der Perspektive oder des Mittels: Person, Zahl, Ort, Zitat, Gegenposition, Rückblick, Zusammenfassung in einem Satz.
- Hintergrund und Vorgeschichte gehören dazu, wenn sie im Material stehen (Rückblick als eigenes Kapitel oder Einschub, chronologisch im Präsens).
- Wiederholungen nur als bewusste, kurze Zwischenbilanz („Halten wir fest: …“), höchstens einmal je drei Kapitel.
- Tonfall: {tone}."""

OUTLINE_TASK = """AUFGABE: Exposé für ein Video von etwa {minutes} Minuten (≈ {words} gesprochene Wörter, {chapters} Kapitel; Einstieg ≈ {hook_words} und Schluss ≈ {outro_words} Wörter, der Rest verteilt auf die Kapitel nach Gewicht).
- Prüfe zuerst ehrlich, wie viel belastbares Material da ist. Reicht es nicht für die Länge, plane weniger Kapitel und kleinere Wortbudgets (die Summe darf dann deutlich unter {words} liegen) – nicht auffüllen.
- Jeder Inhaltspunkt nennt seine Quellen-IDs; NICHT belegte Aussagen kommen nicht vor; Behauptungen und Meinungen mit Urheber.
- Kapitelfolge mit Spannungsbogen: Einstiegsszene → Hintergrund/Vorgeschichte → was genau passiert ist → wer was sagt (Positionen fair nebeneinander) → was umstritten oder offen ist → was als Nächstes kommt. Passe sie dem Thema an.
- Faktenkarten: die wichtigsten belegten Aussagen und Zahlen; jede Karte allein verständlich (volle Namen mit Funktion/Partei, Ort, Datum)."""

CHAPTER_TASK = """AUFGABE: Schreibe {which} des Videos als Sprechtext.

Exposé (verbindlich):
{outline}

Dein Teil: {part}
- Etwa {words} Wörter in segments (±10 %), Segmente zu je 2–4 Sätzen (ein Gedanke je Segment), jede Sachaussage mit Quellen-IDs.
- Nur die Inhalte deines Kapitels – was in anderen Kapiteln steht, nicht vorwegnehmen und nicht wiederholen.
- Das Kapitel beginnt ohne „Kapitel …“-Ansage (der Titel wird eingeblendet). Die Übergangsfrage am Ende des vorigen Kapitels wurde schon gesprochen: nicht wiederholen, sondern direkt mit der Antwort bzw. dem neuen Gedanken einsteigen. Keine Füllsätze wie „Beginnen wir mit …“.
- Keine relativen Zeitangaben („am Dienstag“, „morgen“, „bald“) – immer mit Datum.
- Ordne Faktenkarten (Nummer aus der Kartenliste) dem Segment zu, in dem ihre Aussage gesprochen wird (Feld „card“), sonst leer.
{extra}"""


def _outline_text(o: dict) -> str:
    lines = [f"Titel: {o['title']}", f"Einstiegsszene: {o['cold_open']}", "Leitfragen: " + " / ".join(o.get("questions") or []),
             f"Grundlage: {o.get('basis', '')}"]
    for i, ch in enumerate(o["chapters"], 1):
        lines.append(f"\nKapitel {i}: {ch['title']} (≈ {ch['words']} Wörter) – Frage: {ch['question']}")
        lines += [f"  • {p}" for p in ch.get("points") or []]
        if ch.get("turn"):
            lines.append(f"  → Übergang: {ch['turn']}")
    lines.append(f"\nSchlussgedanke: {o.get('ending', '')}")
    lines.append("\nFaktenkarten:\n" + "\n".join(f"Karte {i}: {c.get('big', '') + ' – ' if c.get('big') else ''}{c.get('text', '')}"
                                                 for i, c in enumerate(o.get("cards") or [], 1)))
    return "\n".join(lines)


def budget(seconds: int) -> dict:
    words = G.target_words(seconds)
    hook = max(60, min(170, round(words * 0.06)))
    outro = max(50, min(140, round(words * 0.05)))
    return {"words": words, "hook_words": hook, "outro_words": outro, "chapters": n_chapters(seconds), "minutes": round(seconds / 60)}


async def source_texts(s, m: G.Material, seconds: int) -> str:
    """Auszüge aus allen Quelltexten (Artikel, im Gespräch gelesene Seiten), je Quelle gleich viel Platz."""
    from app.creator.check import material_for
    from app.verify.claims import focus

    r = {"sources": m.sources, "basis": {"chats": m.chats}}
    try:
        texts = await material_for(s, r, None, [])
    except Exception:  # noqa: BLE001 – ohne Quelltexte geht es (mit weniger Substanz) trotzdem
        return ""
    texts = [(label, t) for label, t in texts if label.startswith("[S") and len((t or "").strip()) > 200]
    if not texts:
        return ""
    total = min(SOURCE_CHARS_MAX, seconds * SOURCE_CHARS_PER_SECOND)
    per = max(1500, total // len(texts))
    parts = [f"### {label}\n{focus(t, [m.title, *m.lines], per) if len(t) > per else t}" for label, t in texts]
    out, size = [], 0
    for p in parts:
        if size + len(p) > total * 1.1:
            break
        out.append(p)
        size += len(p)
    return ("\n\nQuelltexte (Auszüge, UNGEPRÜFT – Aussagen daraus nur mit Quellennennung; die Quellen-ID steht vorn):\n"
            + "\n\n".join(out))


async def material(s, m: G.Material, seconds: int) -> str:
    return G.material_text(m) + await source_texts(s, m, seconds)


def prompts(m_text: str, seconds: int, tone: str) -> tuple[str, str, dict]:
    b = budget(seconds)
    system = LONG_SYSTEM.format(minutes=b["minutes"], tone=G.TONES.get(tone, tone))
    return system, m_text, b


def expected_output(seconds: int) -> int:
    """Erwartete Ausgabe-Tokens aller Aufrufe (Exposé + Kapitel, inkl. Denken)."""
    b = budget(seconds)
    return int(b["words"] * TOKENS_PER_WORD * 1.6 + 3000 + 1500 * b["chapters"])


async def quote(s, cfg, m_text: str, seconds: int, tone: str, models: list[str]) -> list[dict]:
    """Kostenangebot je Modell: Exposé liest das Material voll (Cache-Schreiben), die Kapitel lesen es aus dem Cache."""
    from app.llm.client import count_input_tokens, estimate_usd, rough_input_tokens

    system, user, b = prompts(m_text, seconds, tone)
    n = b["chapters"]
    out_tokens = expected_output(seconds)
    max_out = OUTLINE_MAX_TOKENS + n * CHAPTER_MAX_TOKENS
    counts = await asyncio.gather(*(count_input_tokens(x, system, user, Outline) for x in models))
    rough = rough_input_tokens(system, user)
    rate = cfg.usd_eur_rate
    res = []
    for model, exact in zip(models, counts):
        tin = exact or rough
        # Eingabe: Exposé und erstes Kapitel schreiben je den Cache (1,25 ×; das Ausgabeschema gehört zum Präfix),
        # die übrigen Kapitel lesen ihn (0,1 ×); dazu je Kapitel ~4000 ungecachte Tokens Exposé/Auftrag
        eff_in = int(tin * (2.5 + 0.1 * (n - 1)) + n * 4000)
        e = estimate_usd(cfg, model, eff_in, out_tokens)
        x = estimate_usd(cfg, model, eff_in, max_out)
        res.append({"model": model, "input_tokens": tin, "input_exact": bool(exact), "expected_output_tokens": out_tokens,
                    "output_from_history": False, "max_output_tokens": max_out,
                    "expected_usd": float(e), "expected_eur": float((e * rate).quantize(Decimal("0.0001"))),
                    "max_usd": float(x), "max_eur": float((x * rate).quantize(Decimal("0.0001")))})
    return res


async def make(s, cfg, m: G.Material, seconds: int, tone: str, model: str | None, budget_mode: str, ref_id: int) -> tuple[dict, str, Decimal]:
    """Exposé + Kapitel → (Ergebnis im CreatorOut-Format mit chapters, Modell, Kosten in €). Wirft RuntimeError(status, detail)."""
    from app.db.session import SessionLocal
    from app.llm.client import structured_call

    m_text = await material(s, m, seconds)
    system, shared, b = prompts(m_text, seconds, tone)
    res = await structured_call(s, cfg, system=system, user=OUTLINE_TASK.format(**b), cache_prefix=shared, schema=Outline, purpose=PURPOSE,
                                ref_id=ref_id, model=model, max_tokens=OUTLINE_MAX_TOKENS, expected_output_tokens=3000 + 60 * b["chapters"],
                                budget_mode=budget_mode)
    if res.status != "ok" or not res.parsed:
        raise RuntimeError(res.status, res.detail)
    used, cost = res.model, Decimal(str(res.cost_eur or 0))
    o = res.parsed.model_dump()
    chapters = [ch for ch in o["chapters"] if ch.get("points")] or o["chapters"]
    o["chapters"] = chapters
    outline = _outline_text(o)
    last = len(chapters) - 1

    async def write(i: int, ch: dict):
        extra = []
        if i == 0:
            extra.append(f"- Zusätzlich „hook“ (≈ {b['hook_words']} Wörter): Einstiegsszene im Präsens, dann die Leitfragen, dann der "
                         "Transparenzsatz (Grundlage). Der erste Satz muss sofort tragen.")
        else:
            extra.append("- „hook“ bleibt leer.")
        if i == last:
            extra.append(f"- Zusätzlich „outro“ (≈ {b['outro_words']} Wörter): zurück zur Leitfrage – was beantwortet ist, was offen bleibt; "
                         "Hinweis, dass alle Quellen in der Beschreibung stehen; kurzer letzter Satz.")
        else:
            extra.append(f"- „outro“ bleibt leer. Das Kapitel endet mit dem Übergang: {ch.get('turn') or '(frei)'}")
        prev = f" Vorheriges Kapitel: „{chapters[i - 1]['title']}“ (endete mit: {chapters[i - 1].get('turn', '')})." if i else ""
        part = f"Kapitel {i + 1} von {len(chapters)}: „{ch['title']}“ – Frage: {ch['question']}.{prev}"
        which = "den Einstieg und Kapitel 1" if i == 0 else ("Kapitel {} und den Schluss".format(i + 1) if i == last else f"Kapitel {i + 1}")
        task = CHAPTER_TASK.format(which=which, outline=outline, part=part, words=max(80, int(ch.get("words") or 0)), extra="\n".join(extra))
        async with SessionLocal() as s2:
            r2 = await structured_call(s2, cfg, system=system, user=task, cache_prefix=shared, schema=ChapterOut, purpose=PURPOSE, ref_id=ref_id,
                                       model=used, max_tokens=CHAPTER_MAX_TOKENS, expected_output_tokens=int((ch.get("words") or 300) * TOKENS_PER_WORD * 1.6),
                                       budget_mode="ignore")
            await s2.commit()
        return i, r2

    # erstes Kapitel allein (schreibt den Cache für dieses Schema), die übrigen danach parallel (lesen ihn zu 0,1 ×)
    results = [await write(0, chapters[0])]
    results += await asyncio.gather(*(write(i, ch) for i, ch in enumerate(chapters) if i > 0))
    segs: list[dict] = []
    hook = outro = ""
    failed = []
    for i, r2 in sorted(results, key=lambda x: x[0]):
        cost += Decimal(str(r2.cost_eur or 0))
        if r2.status != "ok" or not r2.parsed:
            failed.append(i)
            continue
        d = r2.parsed.model_dump()
        if i == 0:
            hook = d.get("hook", "").strip()
        if i == last:
            outro = d.get("outro", "").strip()
        for sg in d["segments"]:
            if sg.get("text", "").strip():
                segs.append({**sg, "chapter": i})
    if not segs or len(failed) > len(chapters) // 3:
        raise RuntimeError("error", f"{len(failed)} von {len(chapters)} Kapiteln fehlgeschlagen")
    out = {"title": o["title"], "title_variants": o.get("title_variants") or [], "hook": hook or o.get("cold_open", ""),
           "hook_variants": o.get("hook_variants") or [], "segments": segs, "outro": outro or o.get("ending", ""),
           "cards": o.get("cards") or [], "open_points": o.get("open_points") or [], "caveat": o.get("caveat", ""),
           "hashtags": o.get("hashtags") or [], "neutrality": [],
           "chapters": [{"title": ch["title"], "question": ch["question"]} for ch in chapters],
           "outline": {"questions": o.get("questions") or [], "basis": o.get("basis", ""), "ending": o.get("ending", "")},
           "material_extra": m_text[len(G.material_text(m)):]}
    if failed:
        out["missing_chapters"] = [chapters[i]["title"] for i in failed]
    return out, used, cost


def chapter_starts(r: dict) -> dict[int, int]:
    """Kapitelindex → Index des ersten Segments (für Video, Ablaufplan und App)."""
    out: dict[int, int] = {}
    for i, sg in enumerate(r.get("segments") or []):
        c = sg.get("chapter")
        if isinstance(c, int) and c not in out:
            out[c] = i
    return out


def dumps(o: dict) -> str:
    return json.dumps(o, ensure_ascii=False)

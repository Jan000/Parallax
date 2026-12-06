"""Sprechgerechte Texte für die Sprachausgabe (Handy-TTS) und Audio-Briefings.

Alle Ansichten (Story, Themen-Analyse, Dossier, Artikel, Chat-Antwort, Briefing) werden hier in
Abschnitte mit einzelnen Sätzen zerlegt, damit App und Briefings gleich klingen:
- keine URLs, Klammerverweise oder Markdown,
- Abkürzungen ausgeschrieben (z. B. → zum Beispiel),
- Quellen als „laut tagesschau.de“,
- Sätze einzeln, damit die App den aktuellen Satz hervorheben und dort fortsetzen kann.
"""
from __future__ import annotations

import re

MODEL_NAMES = {"claude-opus-5-5": "Claude Opus", "claude-sonnet-5-5": "Claude Sonnet", "claude-haiku-5-5": "Claude Haiku", "claude-fable-5-2": "Claude Fable"}

# Reihenfolge wichtig: längere Formen zuerst
ABBREV = [
    (r"\bz\.\s?B\.", "zum Beispiel"), (r"\bu\.\s?a\.", "unter anderem"), (r"\bd\.\s?h\.", "das heißt"), (r"\bs\.\s?o\.", "siehe oben"),
    (r"\bu\.\s?U\.", "unter Umständen"), (r"\bo\.\s?Ä\.", "oder Ähnliches"), (r"\bi\.\s?d\.\s?R\.", "in der Regel"), (r"\bv\.\s?a\.", "vor allem"),
    (r"\bbzw\.", "beziehungsweise"), (r"\busw\.", "und so weiter"), (r"\betc\.", "et cetera"), (r"\bca\.", "circa"), (r"\bggf\.", "gegebenenfalls"),
    (r"\binsb\.", "insbesondere"), (r"\bvgl\.", "vergleiche"), (r"\bNr\.", "Nummer"), (r"\bMio\.", "Millionen"), (r"\bMrd\.", "Milliarden"),
    (r"\bTsd\.", "Tausend"), (r"\bDr\.", "Doktor"), (r"\bProf\.", "Professor"), (r"\bSt\.", "Sankt"), (r"\bjhd\.", "Jahrhundert"),
    (r"\bJh\.", "Jahrhundert"), (r"\bevtl\.", "eventuell"), (r"\binkl\.", "inklusive"), (r"\bzzgl\.", "zuzüglich"), (r"\bgem\.", "gemäß"),
    (r"\bAbs\.", "Absatz"), (r"\bArt\.", "Artikel"), (r"\bv\.\s?Chr\.", "vor Christus"), (r"\bn\.\s?Chr\.", "nach Christus"),
]
ABBREV_RE = [(re.compile(p), r) for p, r in ABBREV]

MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]


def _date(m: re.Match) -> str:
    d, mo = int(m.group(1)), int(m.group(2))
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return m.group(0)
    y = m.group(3)
    year = "" if not y else " " + (("20" + y) if len(y) == 2 else y)
    return f"{d}. {MONTHS[mo - 1]}{year}"


def clean(text: str | None) -> str:
    """Markdown, Links, URLs und Sonderzeichen entfernen; Abkürzungen und Einheiten ausschreiben."""
    if not text:
        return ""
    t = text
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"\[([^\]]+)\]\((?:[^()]|\([^)]*\))+\)", r"\1", t)  # [Text](url) → Text
    t = re.sub(r"https?://\S+|www\.\S+|parallax://\S+", "", t)
    t = re.sub(r"\(\s*[,;]?\s*\)", "", t)  # leere Klammern nach entfernten Links
    t = re.sub(r"\[\d+(?:[,–-]\s*\d+)*\]", "", t)  # Fußnoten [1]
    t = re.sub(r"\*\*|__|`|^#+\s*|^>\s*", "", t, flags=re.M)
    t = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", t)
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)
    for rx, rep in ABBREV_RE:
        t = rx.sub(rep, t)
    t = re.sub(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})?(?![\d.])", _date, t)
    t = re.sub(r"(\d)\s?%", r"\1 Prozent", t)
    t = re.sub(r"(\d)\s?€", r"\1 Euro", t)
    t = re.sub(r"€\s?(\d[\d.,]*)", r"\1 Euro", t)
    t = re.sub(r"\$\s?(\d[\d.,]*)", r"\1 Dollar", t)
    t = re.sub(r"(\d)\s?–\s?(\d)", r"\1 bis \2", t)
    t = t.replace("§", "Paragraf ").replace("&", " und ").replace("→", ",").replace("·", ",")
    t = re.sub(r"\s*—\s*|\s+–\s+", ", ", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    t = re.sub(r",\s*,", ",", t)
    return t.strip()


_SPLIT = re.compile(r"(?<=[.!?…])[\"“”»«‘’)]*\s+(?=[A-ZÄÖÜ0-9„\"»(])")
# Kein Satzende: Ordnungszahl („am 8. Dezember“, „der 2. Weltkrieg“) oder Namensinitiale („Donald J. Trump“)
_NO_END = re.compile(r"(?:(?<![\d.,])\d{1,3}|(?<![\w.])[A-ZÄÖÜ])\.$")


def _split(text: str) -> list[str]:
    """In Sätze teilen, ohne nach Ordnungszahlen oder Initialen zu trennen."""
    out: list[str] = []
    for part in _SPLIT.split(text):
        if out and _NO_END.search(out[-1].rstrip()):
            out[-1] = f"{out[-1].rstrip()} {part.lstrip()}"
        else:
            out.append(part)
    return out


def sentences(text: str | None) -> list[str]:
    """Bereinigten Text in Sätze teilen (Absätze bleiben Satzgrenzen)."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n|\n", text or ""):
        c = clean(para)
        if not c:
            continue
        for s in _split(c):
            s = s.strip()
            if len(s) > 1:
                if s[-1] not in ".!?…:“”\"»":
                    s += "."
                out.append(s)
    return out


class Speech:
    """Sammelt Abschnitte: [{heading, sentences}]."""

    def __init__(self, title: str, kind: str, ref_id: int | None = None):
        self.title, self.kind, self.ref_id = title, kind, ref_id
        self.sections: list[dict] = []

    def add(self, heading: str | None, *texts: str | None) -> None:
        sents: list[str] = []
        for t in texts:
            sents += sentences(t)
        if sents:
            self.sections.append({"heading": heading, "sentences": sents})

    def items(self, heading: str, items: list[str]) -> None:
        self.add(heading, *[i for i in items if i])

    def out(self) -> dict:
        n = sum(len(s["sentences"]) for s in self.sections)
        words = sum(len(x.split()) for s in self.sections for x in s["sentences"])
        return {"title": self.title, "kind": self.kind, "ref_id": self.ref_id, "sections": self.sections, "sentence_count": n,
                "minutes": round(words / 150, 1)}  # ~150 Wörter/Minute bei normalem Tempo


def _src(ids: list | None, arts: dict) -> str:
    names: list[str] = []
    for i in ids or []:
        n = arts.get(i, {}).get("source_name")
        if n and n not in names:
            names.append(n)
    if not names:
        return ""
    return " Laut " + (", ".join(names[:-1]) + " und " + names[-1] if len(names) > 1 else names[0]) + "."


def _item(x: dict, key: str, arts: dict, with_sources: bool) -> str:
    t = (x.get(key) or "").strip().rstrip(".") + "."
    if x.get("by"):
        t = t[:-1] + f", so {x['by']}."
    if with_sources:
        t += _src(x.get("article_ids"), arts)
    return t


def _bubble_names(bubbles: list[dict]) -> dict:
    return {b["slug"]: b["name"] for b in bubbles}


def story_speech(s: dict, bubbles: list[dict], with_sources: bool = True) -> dict:
    a = s.get("analysis")
    title = (a or {}).get("neutral_headline") or s["headline"]
    sp = Speech(title, "story", s["id"])
    arts = {x["id"]: x for x in s.get("articles", [])}
    intro = f"{title}. {s['source_count']} Quellen berichten."
    if not a:
        sp.add(None, intro, "Für diese Story liegt noch keine Analyse vor. Die Schlagzeilen der Quellen:")
        sp.items("Schlagzeilen", [f"{x['source_name']}: {x['title']}" for x in s.get("articles", [])[:8]])
        return sp.out()
    age = f"Analyse von {MODEL_NAMES.get(a['model'], 'einem KI-Modell')}."
    sp.add(None, intro, age, a.get("summary"))
    for heading, key in (("Gesicherte Fakten", "facts"), ("Unbestätigte Behauptungen", "claims"), ("Meinungen und Wertungen", "opinions")):
        if a.get(key):
            sp.items(heading, [heading + ":"] + [_item(x, "text", arts, with_sources) for x in a[key]])
    if a.get("framing"):
        names = _bubble_names(bubbles)
        lines = ["So setzen die Bubbles ihre Schwerpunkte:"]
        for f in a["framing"]:
            n = names.get(f.get("bubble"), f.get("bubble"))
            part = f"{n}: {(f.get('emphasis') or '').rstrip('.')}."
            if f.get("tone"):
                part += f" Ton: {f['tone'].rstrip('.')}."
            lines.append(part)
        sp.items("Framing je Bubble", lines)
    if a.get("missing_context"):
        sp.add("Fehlender Kontext", "Fehlender Kontext:", a["missing_context"])
    b = s.get("analysis_basis") or {}
    if b.get("new_articles"):
        sp.add(None, f"Hinweis: Seit der Analyse sind {b['new_articles']} neue Artikel eingegangen.")
    return sp.out()


def topic_speech(t: dict, bubbles: list[dict], with_sources: bool = True) -> dict:
    r = t.get("result") or {}
    title = r.get("title") or t["query"]
    sp = Speech(title, "topic", t["id"])
    arts = {x["id"]: x for x in t.get("articles", [])}
    sp.add(None, f"Themen-Analyse: {title}.", r.get("overview"))
    if r.get("current_state"):
        sp.add("Aktueller Stand", "Zum aktuellen Stand:", r["current_state"])
    if r.get("timeline"):
        sp.items("Zeitachse", ["Die wichtigsten Ereignisse:"] + [f"{e.get('date', '')}: {e.get('event', '')}" for e in r["timeline"][-8:]])
    for heading, key in (("Gesicherte Fakten", "facts"), ("Unbestätigte Behauptungen", "claims"), ("Meinungen und Wertungen", "opinions")):
        if r.get(key):
            sp.items(heading, [heading + ":"] + [_item(x, "text", arts, with_sources) for x in r[key]])
    if r.get("bubble_views"):
        names = _bubble_names(bubbles)
        sp.items("Sicht der Bubbles", ["Die Sicht der Bubbles:"] + [f"{names.get(v.get('bubble'), v.get('bubble'))}: {v.get('summary', '')}" for v in r["bubble_views"]])
    if r.get("blindspots"):
        sp.items("Blindspots", ["Blindspots:"] + [b.get("text", "") for b in r["blindspots"]])
    if r.get("open_questions"):
        sp.items("Offene Fragen", ["Offene Fragen:"] + r["open_questions"])
    return sp.out()


def dossier_speech(data: dict, bubbles: list[dict], with_sources: bool = True) -> dict:
    v = data["current"]
    sp = Speech(data["name"], "dossier", data["id"])
    arts = {x["id"]: x for x in data.get("articles", [])}
    sp.add(None, f"Dossier {data['name']}, Stand {v['version']}.", v.get("status_summary"))
    if v.get("changes_since_last"):
        sp.items("Neu seit dem letzten Stand", ["Neu seit dem letzten Stand:"] + [_item(c, "text", arts, with_sources) for c in v["changes_since_last"]])
    if v.get("confirmed_facts"):
        sp.items("Gesicherte Fakten", ["Gesicherte Fakten:"] + [_item(f, "text", arts, with_sources) for f in v["confirmed_facts"]])
    if v.get("contested_narratives"):
        names = _bubble_names(bubbles)
        lines = ["Umstrittene Darstellungen:"]
        for n in v["contested_narratives"]:
            lines.append(n.get("claim", ""))
            lines += [f"{names.get(p.get('bubble'), p.get('bubble'))}: {p.get('position', '')}" for p in n.get("positions", [])]
        sp.items("Umstrittene Narrative", lines)
    if v.get("open_questions"):
        sp.items("Offene Fragen", ["Offene Fragen:"] + v["open_questions"])
    if data.get("new_since_current"):
        sp.add(None, f"Hinweis: Seit diesem Stand sind {data['new_since_current']} neue Artikel eingegangen.")
    return sp.out()


def article_speech(a: dict) -> dict:
    sp = Speech(a["title"], "article", a["id"])
    kind = {"video": "Transkript des Videos", "audio": "Transkript der Sendung"}.get(a.get("media_type") or "text", "Artikel")
    sp.add(None, f"{a['title']}. {kind} von {a.get('source_name') or 'unbekannter Quelle'}.")
    body = a.get("text") or a.get("lead") or ""
    # lange Texte in Abschnitte zu ~12 Sätzen, damit Springen möglich ist
    sents = sentences(body)
    for i in range(0, len(sents), 12):
        sp.sections.append({"heading": f"Teil {i // 12 + 1}" if len(sents) > 12 else None, "sentences": sents[i:i + 12]})
    if not sents:
        sp.add(None, "Für diesen Beitrag liegt kein Text vor.")
    return sp.out()


def markdown_speech(title: str, md: str, kind: str = "chat", ref_id: int | None = None) -> dict:
    """Freier Markdown-Text (z. B. Chat-Antwort): Überschriften werden zu Abschnitten."""
    sp = Speech(title, kind, ref_id)
    heading, buf = None, []
    for line in (md or "").splitlines():
        m = re.match(r"^#{1,6}\s+(.*)|^\*\*([^*]+)\*\*:?\s*$", line.strip())
        if m:
            sp.add(heading, "\n".join(buf))
            heading, buf = clean(m.group(1) or m.group(2)), [clean(m.group(1) or m.group(2)) + "."]
        else:
            buf.append(line)
    sp.add(heading, "\n".join(buf))
    return sp.out()


def briefing_speech(b: dict) -> dict:
    sp = Speech(b.get("title") or "Briefing", "briefing", b.get("id"))
    for x in b.get("sections", []):
        sents = sentences(x.get("text"))
        if sents:
            sp.sections.append({"heading": x.get("heading"), "sentences": sents, "story_ids": x.get("story_ids", [])})
    return sp.out()

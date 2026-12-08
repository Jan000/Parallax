"""Creator-Modus: aus belegtem Material ein kurzes Sprechskript, Faktenkarten und einen Quellenblock erzeugen.

Material:
- story: neueste Analyse (Fakten mit Ergebnis der Belegprüfung, Behauptungen mit Urheber, Meinungen, Framing, Kontext),
- topic: Themen-Analyse (Überblick, Fakten, Behauptungen, Zeitachse, Sicht der Bubbles),
- chat: letzte Antwort des Recherche-Assistenten (z. B. eine Behauptungsprüfung) mit ihren Links,
- project: Notizen und das Material der enthaltenen Storys/Themen-Analysen.
Quellen werden im Prompt als S1, S2 … geführt; Links kommen aus der Datenbank bzw. dem Gesprächstext, nie vom Modell.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Article, Bubble, ChatMessage, ProjectItem, Source, StoryAnalysis, TopicAnalysis

PURPOSE = "creator"
MAX_TOKENS = 12000
DEFAULT_OUTPUT = 2500
WORDS_PER_SECOND = 2.4


class Segment(BaseModel):
    text: str = Field(description="Gesprochener Satz/Abschnitt")
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs (S1 …) für die Aussage; leer bei Überleitungen")
    card: int | None = Field(None, description="Nummer der Faktenkarte (1 = erste Karte in cards), die zu diesem Segment eingeblendet wird; sonst leer")


class Bar(BaseModel):
    label: str = Field(description="Bezeichnung, z. B. „AfD“ oder „2024“")
    value: float = Field(description="Zahlenwert aus dem Material")
    shown: str = Field("", description="Angezeigter Wert mit Einheit, z. B. „39 Sitze“")


class Card(BaseModel):
    text: str = Field(description="Eine Aussage für eine Bildkarte, max. 140 Zeichen")
    status: Literal["belegt", "umstritten", "unklar", "meinung"]
    by: str = Field("", description="Bei umstritten/meinung: wer das sagt")
    refs: list[str] = Field(default_factory=list)
    big: str = Field("", description="Optional: nur eine Zahl mit Einheit oder Bezug, groß über der Aussage, z. B. „42 von 83“ oder „1,8 Tonnen“ (Werte aus dem Material); ohne Zahl leer lassen")
    bars: list[Bar] = Field(default_factory=list, description="Optional: 2–5 vergleichbare Werte derselben Einheit aus dem Material als Balken")


class Issue(BaseModel):
    quote: str = Field(description="Wörtliche Stelle aus dem Skript des Nutzers")
    problem: str = Field(description="Was daran nicht neutral oder nicht belegt ist")
    suggestion: str = Field(description="Neutralerer, belegter Formulierungsvorschlag")


class CreatorOut(BaseModel):
    title: str = Field(description="Arbeitstitel des Videos, sachlich, max. 70 Zeichen")
    title_variants: list[str] = Field(default_factory=list, description="2 alternative Titel, ebenso sachlich")
    hook: str = Field(description="Einstiegssatz, der neugierig macht, ohne zu übertreiben")
    hook_variants: list[str] = Field(default_factory=list, description="2 alternative Einstiegssätze mit anderem Ansatz (z. B. Frage, Zahl, Alltagsbezug), ohne Übertreibung und ohne neue Fakten")
    segments: list[Segment]
    outro: str = Field(description="Schluss: Einordnung, was offen ist, Hinweis auf Quellen in der Beschreibung")
    cards: list[Card] = Field(description="3–6 Faktenkarten")
    open_points: list[str] = Field(default_factory=list, description="1–3 kurze Punkte für die Abschlusskarte: was offen, unklar oder noch nicht entschieden ist")
    caveat: str = Field(description="Was unklar/umstritten ist und im Video nicht als Tatsache dargestellt werden darf")
    hashtags: list[str] = Field(description="Bis zu 5 sachliche Hashtags ohne #-Zeichen")
    neutrality: list[Issue] = Field(default_factory=list, description="Nur wenn ein eigenes Skript geprüft werden soll")


# Erzählhandwerk – abgeleitet aus einer Analyse deutschsprachiger Erklärkanäle (docs/creator-erzaehlen.md):
# Einstieg als Szene im Präsens, Leitfragen, Transparenz über die Datenlage, Kapitel mit eigener Frage, kurze Sätze,
# offene Schleifen statt Alarmsprache, Schluss mit Rückbezug auf die Leitfrage.
NEUTRAL_RULES = """Regeln (immer):
- Verwende nur das gelieferte Material. Als Tatsache darfst du nur darstellen, was dort als belegt markiert ist. Behauptungen und Meinungen nur mit Urheber („laut …“, „X sagt …“). Quelltexte (Auszüge mit [S…]) sind ungeprüft: daraus nur mit Quellennennung oder als Hintergrund, der eindeutig dort steht.
- Neutral: keine Wertung von Parteien, Personen oder Medien; unterschiedliche Sichtweisen fair nebeneinander, wichtige Gegenpositionen nie weglassen. Kein Clickbait, keine Angst- oder Empörungssprache, keine Spekulation über Motive, keine Wahl- oder Handlungsempfehlung.
- Kennzeichnungen im Material beachten: „NICHT belegt“ nie verwenden; „nur teilweise belegt“ nur vorsichtig und mit der Einschränkung aus dem Prüfhinweis; „ungeprüft“ nur mit Quellennennung („laut …“). Bei Behauptungen mit nicht belegter Zuschreibung nicht behaupten, dass diese Person das gesagt hat.
- Zeitlos verständlich: Videos werden noch Wochen später gesehen. Keine relativen Zeitangaben („gestern“, „am Dienstag“, „nächste Woche“) – immer mit Datum („am 8. Dezember 2026“). Der Stand des Materials steht oben.
- Zahlen gerundet und mit Bezug; beim Runden darf sich die Aussage nicht ändern. Vergleiche („fast jeder Dritte“) nur, wenn sie rechnerisch genau stimmen. Fachbegriffe beim ersten Auftreten in einem Halbsatz erklären.
- Jede Sachaussage in segments bekommt ihre Quellen-IDs (S1 …). Erfinde keine IDs, keine Links, keine Zitate. Einstieg und Schluss enthalten keine Sachaussagen, die nicht auch in einem Segment mit Quelle stehen.
- Reicht das Material nicht für die gewünschte Länge, wird das Video kürzer – nie auffüllen, nichts wiederholen, nichts aus Vorwissen ergänzen.
- Schreibe auf Deutsch."""

STORYCRAFT = """Erzählhandwerk (so arbeiten gute Erklärkanäle):
- Einstieg mitten im Geschehen: eine konkrete Szene, Person, Zahl oder ein Widerspruch aus dem Material, im Präsens erzählt und fürs Bild gedacht („Das ist …“, „Am 8. Dezember 2026 sitzt … im …“). Keine Begrüßung, kein „In diesem Video …“, kein „Lass uns …“.
- Gleich danach die Leitfrage: Welche Frage beantwortet dieses Video? Ehrlich – nur, was das Material beantworten kann oder offen benennt.
- Transparenz als Stilmittel: knapp sagen, worauf das Wissen beruht und was niemand sicher weiß („Was bekannt ist, stammt aus …“, „Ob …, ist offen.“).
- Spannung entsteht aus Fragen, Widersprüchen und offenen Schleifen – nie aus Dramatisierung: eine Frage aufwerfen und später auflösen, Gegensätze nebeneinanderstellen („Einerseits … Andererseits …“), Wendepunkte mit einem kurzen Satz markieren. Jede aufgeworfene Frage wird beantwortet oder ausdrücklich als offen benannt.
- Konkret statt abstrakt: Menschen mit Namen und Funktion, Orte, Daten, Zahlen mit Bezug. Vom Einzelfall zum großen Zusammenhang und zurück. Abläufe chronologisch im Präsens erzählen.
- Fürs Bild schreiben: Personen, Orte, Zahlen, Verläufe, Dokumente und Gegenpositionen so beim Namen nennen, dass das Video sie zeigen kann (Foto der Person, Karte, Diagramm, Zitat, Schlagzeile).
- Rhythmus: im Schnitt 9–12 Wörter je Satz, kurze und längere Sätze im Wechsel, aktive Verben. Rhetorische Fragen sparsam – vor allem für die Leitfrage und Übergänge. Übergänge abwechslungsreich („Doch …“, „Dazu kommt …“, „Die andere Seite …“), nie zweimal gleich.
- Schluss: zurück zur Leitfrage – was ist beantwortet, was ist offen, was ist als Nächstes angekündigt (mit Datum, falls im Material); letzter Satz kurz und klar. Kein Aufruf zum Abonnieren."""

SYSTEM_PROMPT = """Du schreibst Sprechskripte für kurze, sachliche Erklärvideos über Politik und Nachrichten (TikTok, Reels, Shorts).

""" + NEUTRAL_RULES + """

""" + STORYCRAFT + """

Aufbau und Länge:
- Das gesprochene Skript (hook + segments + outro) hat HÖCHSTENS {words} Wörter (≈ {seconds} Sekunden), etwa {segments} Segmente. Zähle nach; lieber etwas kürzer.
- hook: 1–2 Sätze – Szene/Zahl/Widerspruch und Leitfrage in einem. In kurzen Videos zählt jede Sekunde: der erste Satz muss tragen.
- segments: je ein neuer Gedanke, der an den vorigen anknüpft: Worum geht es → was ist belegt → wo widersprechen sich Angaben oder Seiten → was bleibt offen.
- outro: Antwort auf die Leitfrage in einem Satz, was offen ist, Hinweis auf die Quellen in der Beschreibung.
- Tonfall: {tone}.
- Ordne jeder Faktenkarte das Segment zu, in dem ihre Aussage gesprochen wird (Feld „card“ im Segment), damit sie im Video dort eingeblendet werden kann.
- Faktenkarten (werden als Carousel mit Titel- und Abschlusskarte geteilt): Bei Zahlen „big“ für den Kernwert nutzen; „bars“ nur für echte Vergleiche gleicher Einheit, alle Werte aus dem Material. Je eine prägnante Aussage; Status ehrlich (belegt / umstritten / unklar / meinung). Jede Karte wird auch allein als Bild geteilt und muss ohne Video verständlich sein: volle Namen mit Funktion oder Partei, Ort bzw. Land, Datum ausgeschrieben, kein „er“, „dort“, „die Wahl“ ohne Bezug.
- Titel: sachlich und neugierig machend, eine Frage oder ein konkreter Befund – keine Großbuchstaben-Wörter, keine Ausrufezeichen."""

NEUTRALITY_PROMPT = """
Zusätzlich: Prüfe das folgende eigene Skript des Nutzers auf Neutralität und Belegbarkeit anhand des Materials. Liste in „neutrality“ jede Stelle, die wertet, zuspitzt, Meinung als Tatsache darstellt, eine Gegenposition weglässt oder nicht vom Material gedeckt ist – mit konkretem Verbesserungsvorschlag. Ist alles in Ordnung, bleibt die Liste leer.

Skript des Nutzers:
"""


def _de_dt(d: datetime | None) -> str:
    if not d:
        return "unbekanntem Datum"
    d = d.astimezone()
    return f"{WEEKDAYS[d.weekday()]}, {d:%d.%m.%Y}"


WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")


class Material:
    def __init__(self) -> None:
        self.title = ""
        self.lines: list[str] = []
        self.sources: dict[str, dict] = {}  # S-ID → {name, title, url, date, article_id?}
        self._by_key: dict[str, str] = {}
        self.stand: datetime | None = None  # jüngster Stand des Materials (Analyse bzw. Antwort)
        self.parts: list[dict] = []  # Herkunft: {kind, id, analysis_id?, analyzed_at, model}
        self.chats: list[int] = []  # Gespräche, deren gelesenes Material für die Prüfung zählt
        self.verdict: dict | None = None  # Behauptungsprüfung: {claim, rating, summary}

    def src(self, key: str, name: str, title: str | None, url: str | None, date: datetime | None, article_id: int | None = None) -> str:
        if key in self._by_key:
            return self._by_key[key]
        sid = f"S{len(self.sources) + 1}"
        self._by_key[key] = sid
        self.sources[sid] = {"name": name, "title": title, "url": url, "date": date.date().isoformat() if date else None}
        if article_id:
            self.sources[sid]["article_id"] = article_id
        return sid

    def seen(self, kind: str, ref: int, at: datetime | None, model: str | None = None, analysis_id: int | None = None) -> None:
        if at and (self.stand is None or at > self.stand):
            self.stand = at
        self.parts.append({"kind": kind, "id": ref, "analysis_id": analysis_id, "analyzed_at": at.isoformat() if at else None, "model": model})


async def _article_sources(s, m: Material, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await s.execute(select(Article, Source.name).join(Source, Source.id == Article.source_id).where(Article.id.in_(ids)))).all()
    return {a.id: m.src(f"a{a.id}", name, a.title, a.url_canonical, a.published_at or a.fetched_at, a.id) for a, name in rows}


def fact_status(check: dict | None, verified: bool) -> str:
    """Kennzeichnung eines Fakts nach der Belegprüfung (app/verify/evidence.py)."""
    if not verified:
        return "ungeprüft – nur mit Quellennennung („laut …“)"
    v = (check or {}).get("verdict")
    if v == "belegt":
        return "belegt"
    if v == "teilweise":
        note = (check or {}).get("note")
        return "nur teilweise belegt – vorsichtig formulieren" + (f"; Prüfhinweis: {note}" if note else "")
    return "NICHT belegt – nicht verwenden"


def attribution_status(check: dict | None, verified: bool) -> str:
    """Zuschreibung einer Behauptung/Meinung: steht in der Quelle, dass genau diese Person das sagt?"""
    if not verified:
        return ""
    v = (check or {}).get("verdict")
    if v == "belegt":
        return ""
    if v == "teilweise":
        note = (check or {}).get("note")
        return " (Zuschreibung nur teilweise belegt – vorsichtig" + (f"; Prüfhinweis: {note}" if note else "") + ")"
    return " (Zuschreibung NICHT belegt – nicht verwenden)"


def _checks(verification: dict | None) -> tuple[dict, bool]:
    v = verification or {}
    return v.get("items") or {}, v.get("status") in ("ok", "partial")


def _at(lst: list, i: int) -> dict | None:
    return lst[i] if i < len(lst) else None


def _refs(it: dict, amap: dict[int, str]) -> str:
    ids = [amap[a] for a in (it.get("article_ids") or []) if a in amap]
    return f" [{', '.join(dict.fromkeys(ids))}]" if ids else ""


async def _story(s, m: Material, story_id: int) -> None:
    an = await s.scalar(select(StoryAnalysis).where(StoryAnalysis.story_id == story_id).order_by(StoryAnalysis.version.desc()).limit(1))
    if an is None:
        raise ValueError("Für diese Story gibt es noch keine Analyse.")
    m.title = m.title or an.neutral_headline
    ids = {a for sec in (an.facts, an.claims, an.opinions, an.framing) for it in (sec or []) for a in (it.get("article_ids") or [])}
    amap = await _article_sources(s, m, sorted(ids))
    checks, verified = _checks(an.verification)
    m.seen("story", story_id, an.created_at, an.model, an.id)
    m.lines.append(f"## Story: {an.neutral_headline} (Analyse vom {_de_dt(an.created_at)})\n{an.summary or ''}")
    for i, f in enumerate(an.facts or []):
        m.lines.append(f"- Fakt ({fact_status(_at(checks.get('facts') or [], i), verified)}): {f.get('text')}{_refs(f, amap)}")
    for i, c in enumerate(an.claims or []):
        st = attribution_status(_at(checks.get("claims") or [], i), verified)
        m.lines.append(f"- Behauptung von {c.get('by')}{st}: {c.get('text')}{_refs(c, amap)}")
    for i, o in enumerate(an.opinions or []):
        st = attribution_status(_at(checks.get("opinions") or [], i), verified)
        m.lines.append(f"- Meinung von {o.get('by')}{st}: {o.get('text')}{_refs(o, amap)}")
    bubbles = {b.slug: b.name for b in (await s.scalars(select(Bubble))).all()}
    for fr in an.framing or []:
        m.lines.append(f"- Darstellung {bubbles.get(fr.get('bubble'), fr.get('bubble'))}: {fr.get('emphasis')} (Ton: {fr.get('tone')}){_refs(fr, amap)}")
    if an.missing_context:
        m.lines.append(f"- Fehlender Kontext: {an.missing_context}")


async def _topic(s, m: Material, topic_id: int) -> None:
    t = await s.get(TopicAnalysis, topic_id)
    if t is None or not t.result:
        raise ValueError("Themen-Analyse nicht gefunden oder nicht fertig.")
    r = t.result
    m.title = m.title or r.get("title") or t.query
    amap = await _article_sources(s, m, list(t.article_ids or []))
    checks, verified = _checks(t.verification)
    done = t.finished_at or t.created_at
    m.seen("topic", topic_id, done, t.model, t.id)
    m.lines.append(f"## Thema: {r.get('title') or t.query} (Analyse vom {_de_dt(done)})\n{r.get('overview') or ''}\nAktueller Stand: {r.get('current_state') or ''}")
    for i, f in enumerate(r.get("facts") or []):
        m.lines.append(f"- Fakt ({fact_status(_at(checks.get('facts') or [], i), verified)}): {f.get('text')}{_refs(f, amap)}")
    for i, c in enumerate(r.get("claims") or []):
        st = attribution_status(_at(checks.get("claims") or [], i), verified)
        m.lines.append(f"- Behauptung von {c.get('by')}{st}: {c.get('text')}{_refs(c, amap)}")
    for i, e in enumerate((r.get("timeline") or [])[:12]):
        st = fact_status(_at(checks.get("timeline") or [], i), verified)
        m.lines.append(f"- Zeitachse {e.get('date')} ({st}): {e.get('event')}{_refs(e, amap)}")
    for v in r.get("bubble_views") or []:
        m.lines.append(f"- Sicht {v.get('bubble')}: {v.get('summary')}{_refs(v, amap)}")


CLAIM_SPLIT = "Zu prüfende Behauptung:"
RATING = re.compile(r"\*\*\s*Einordnung:\s*([^*\n]+?)\s*\*\*\s*\n+(.*?)(?:\n#|\Z)", re.S)
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def parse_verdict(answer: str) -> tuple[str, str] | None:
    """Einordnung und Fazit aus einer Prüfantwort (Format von CLAIM_PROMPT)."""
    mt = RATING.search(answer)
    if not mt:
        return None
    rating = mt.group(1).strip().strip("<>").lower()
    summary = _MD_LINK.sub(r"\1", mt.group(2).strip().split("\n\n")[0])
    return rating, summary


async def _chat(s, m: Material, session_id: int) -> None:
    from app.api.chat import assistant_text
    from app.db.models import ChatSession

    sess = await s.get(ChatSession, session_id)
    msgs = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
    answers = [(msg, t) for msg in msgs if msg.role == "assistant" and (t := assistant_text(msg.content or []))]
    if not answers:
        raise ValueError("Das Gespräch enthält noch keine Antwort.")
    text = "\n\n".join(t for _m, t in answers).strip()
    last_msg, last_text = answers[-1]
    m.seen("chat", session_id, last_msg.created_at, sess.model if sess else None)
    m.chats.append(session_id)

    # Links, die auf Artikel in der Datenbank zeigen, als Artikelquelle führen (dann ist ihr Text für die Prüfung verfügbar)
    urls = list(dict.fromkeys(u for _t, u in _MD_LINK.findall(text) if u.startswith("http")))
    known: dict[str, tuple[int, str, str | None, datetime | None]] = {}
    if urls:
        rows = (await s.execute(select(Article.id, Article.url_canonical, Source.name, Article.title, Article.published_at)
                                .join(Source, Source.id == Article.source_id).where(Article.url_canonical.in_(urls)))).all()
        known = {u: (aid, name, title, pub) for aid, u, name, title, pub in rows}

    def link(mt: re.Match) -> str:
        url = mt.group(2)
        if url.startswith("parallax://"):
            return mt.group(1)
        if url in known:
            aid, name, title, pub = known[url]
            sid = m.src(f"a{aid}", name, title, url, pub, aid)
        else:
            sid = m.src(url, re.sub(r"^www\.", "", url.split("/")[2]) if "//" in url else url, mt.group(1), url, None)
        return f"{mt.group(1)} [{sid}]"

    m.title = m.title or (sess.title if sess else "") or "Recherche"
    m.lines.append(f"## Recherche-Ergebnis vom {_de_dt(last_msg.created_at)} (Belege als [S…])\n" + _MD_LINK.sub(link, text[-12000:]))

    # Ergebnis der Belegprüfung der Teilaussagen (app/verify/claims.py)
    v = last_msg.verification or {}
    items = (v.get("items") or {}).get("teilaussagen") or []
    stmts = v.get("statements") or []
    if v.get("status") == "ok" and items:
        m.lines.append("### Belegprüfung der Teilaussagen (gegen das gelesene Material)")
        for st, it in zip(stmts, items, strict=False):
            verdict = it.get("verdict")
            label = {"belegt": "belegt", "teilweise": "nur teilweise belegt – vorsichtig formulieren"}.get(verdict, "NICHT belegt – nicht als Tatsache verwenden")
            note = f"; Prüfhinweis: {it['note']}" if it.get("note") and verdict != "belegt" else ""
            m.lines.append(f"- ({label}{note}) {st}")
    elif (sess and (sess.context or {}).get("kind") == "claim"):
        m.lines.append("(Belegprüfung der Teilaussagen fehlt – Sachaussagen nur mit Quellennennung verwenden.)")

    if sess and (sess.context or {}).get("kind") == "claim" and (pv := parse_verdict(last_text)):
        first_user = next((msg for msg in msgs if msg.role == "user"), None)
        claim = ""
        if first_user:
            raw = "\n".join(b.get("text", "") for b in (first_user.content or []) if isinstance(b, dict) and b.get("type") == "text")
            claim = raw.split(CLAIM_SPLIT, 1)[-1].strip()
        m.verdict = {"claim": claim[:400], "rating": pv[0], "summary": pv[1][:400]}
        m.lines.append(f"### Geprüfte Behauptung\n„{claim[:400]}“ – Einordnung: {pv[0]}")


async def collect(s, kind: str, ref_id: int) -> Material:
    m = Material()
    if kind == "story":
        await _story(s, m, ref_id)
    elif kind == "topic":
        await _topic(s, m, ref_id)
    elif kind == "chat":
        await _chat(s, m, ref_id)
    elif kind == "project":
        from app.db.models import Project

        p = await s.get(Project, ref_id)
        if p is None:
            raise ValueError("Projekt nicht gefunden")
        m.title = p.name
        items = (await s.scalars(select(ProjectItem).where(ProjectItem.project_id == ref_id).order_by(ProjectItem.created_at))).all()
        notes = [f"- Notiz: {x.note}" for x in items if x.note]
        if notes:
            m.lines.append("## Notizen des Nutzers (nicht automatisch belegt)\n" + "\n".join(notes))
        for x in items[:8]:
            try:
                if x.kind == "story":
                    await _story(s, m, x.ref_id)
                elif x.kind == "topic":
                    await _topic(s, m, x.ref_id)
                elif x.kind == "chat":
                    await _chat(s, m, x.ref_id)
            except ValueError:
                continue
    if not m.lines:
        raise ValueError("Kein verwertbares Material gefunden.")
    return m


TONES = {"sachlich": "sachlich und ruhig, erzählend wie eine gute Dokumentation", "locker": "locker und direkt (duzen), aber seriös",
         "jung": "jugendgerecht, einfach, duzen, ohne Anbiederung"}
LENGTHS = (30, 60, 90, 180, 300, 600, 900, 1200)  # Vorschläge der App; frei wählbar zwischen 20 s und 25 min
LONG_FROM = 150  # ab dieser Länge: Langform mit Exposé und Kapiteln (creator/longform.py)


def is_long(seconds: int) -> bool:
    return seconds >= LONG_FROM


def prompts(m: Material, seconds: int, tone: str, own_script: str | None) -> tuple[str, str]:
    words = target_words(seconds)
    tone_txt = TONES.get(tone, tone)
    system = SYSTEM_PROMPT.format(words=words, seconds=seconds, tone=tone_txt, segments=max(3, seconds // 12))
    user = material_text(m)
    if own_script:
        user += "\n" + NEUTRALITY_PROMPT + own_script.strip()[:6000]
    return system, user


def target_words(seconds: int) -> int:
    return int(seconds * WORDS_PER_SECOND)


def material_text(m: Material) -> str:
    """Material + Quellenliste (wird mit dem Ergebnis gespeichert, damit Nachbesserungen dieselben Quellen-IDs nutzen)."""
    srcs = "\n".join(f"{sid}: {v['name']} – {v.get('title') or ''} ({_de(v.get('date')) or 'o. D.'})" for sid, v in m.sources.items())
    today = datetime.now(UTC).astimezone()
    head = f"Heute ist {WEEKDAYS[today.weekday()]}, {today:%d.%m.%Y}. Stand des Materials: {_de_dt(m.stand)}."
    return head + "\n\nMaterial:\n" + "\n".join(m.lines) + "\n\nQuellen:\n" + srcs


# ---------------------------------------------------------------- Gezielte Nachbesserung
REVISE_ACTIONS = {
    "kuerzer": "Kürze den Teil deutlich (etwa ein Drittel weniger Wörter), ohne Einschränkungen, Urheber oder Daten zu verlieren. Keine zusätzlichen Aussagen.",
    "lebendiger": "Formuliere den Teil lebendiger und anschaulicher: kurze und längere Sätze abwechseln, aktive Verben, ein konkreter Einstieg, verbindende Übergänge, Zahlen mit Bezug. Dieselben Aussagen und Urheber, keine neuen Fakten, keine Übertreibung, keine Wertung; höchstens so viele Wörter wie vorher.",
    "einfacher": "Formuliere den Teil einfacher: kürzere Sätze, Alltagswörter. Nur umformulieren – dieselben Aussagen, keine zusätzlichen, höchstens so viele Wörter wie vorher.",
    "einstieg": "Schreibe einen neuen Einstieg mit anderem Ansatz (Frage, Zahl oder Alltagsbezug), sachlich, ohne Übertreibung, ohne neue Fakten, etwa gleich lang.",
    "gegenposition": "Ergänze in einem Satz die wichtigste Gegenposition oder Sicht der anderen Seite zu genau dieser Aussage aus dem Material (mit Urheber und Quellen-ID). Keine anderen Themen, keine Wiederholungen; höchstens ein Satz länger als vorher – kürze dafür anderes. Steht die Gegenposition schon da, formuliere sie nur klarer.",
}
REVISE_SYSTEM = """Du überarbeitest einen Teil eines kurzen, neutralen Nachrichtenvideo-Skripts. Auftrag: {action}
Regeln: nur Material verwenden, nichts Neues erfinden; NICHT belegte Aussagen nicht verwenden; Behauptungen und Meinungen nur mit Urheber;
keine relativen Zeitangaben; Ton wie bisher. Quellen-IDs (S1 …) nur aus der Quellenliste. Schreibe auf Deutsch."""


GROUND_SYSTEM = """Du überarbeitest einen Abschnitt eines kurzen, neutralen Nachrichtenvideo-Skripts, bei dem die Belegprüfung Lücken
gefunden hat. Du erhältst die Quellenliste (S1 …), Quelltexte (mit [S…] markiert, wenn sie einer Quelle zugeordnet sind), den Abschnitt
und das Prüfergebnis. Formuliere den Abschnitt so, dass jede Aussage von den Quelltexten gedeckt ist:
- Belegtes behalten, Zahlen, Urheber und Einschränkungen so wie im Quelltext.
- Für bisher unbelegte Aussagen die passende Stelle in den Quelltexten suchen und sinngemäß mit Urheber wiedergeben; deren Quellen-ID angeben.
- Was die Quelltexte nicht hergeben, streichen oder ausdrücklich als offen kennzeichnen – nie aus Vorwissen ergänzen.
- Quellen-IDs nur aus der Quellenliste; Texte ohne [S…] dienen nur der Orientierung, nicht als Beleg.
- Etwa gleich lang, Ton wie bisher, keine relativen Zeitangaben. Schreibe auf Deutsch.
„note“: ein Satz, was du geändert hast (für den Nutzer)."""


class GroundedPart(BaseModel):
    text: str
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs der Aussagen in diesem Teil")
    note: str = ""


def ground_prompt(r: dict, i: int, mat: list[tuple[str, str]]) -> str:
    """Nutzertext für „Mit Quellen neu belegen“: Quellenliste, passende Stellen aller Quelltexte, Abschnitt, Prüfergebnis."""
    from app.verify.claims import focus

    seg = (r.get("segments") or [])[i]
    chk = ((r.get("check") or {}).get("segments") or [None] * (i + 1))[i] or {}
    src = "\n".join(f"{k}: {v.get('name')} – {v.get('title') or ''} ({v.get('url') or ''})" for k, v in (r.get("sources") or {}).items())
    per = max(1500, min(6000, 90_000 // max(1, len(mat))))
    texts = "\n\n".join(f"{label}\n{focus(txt, [seg.get('text', '')], per)}" for label, txt in mat)
    verdict = f"Prüfergebnis: {chk.get('verdict', 'nicht geprüft')}" + (f" – {chk['note']}" if chk.get("note") else "")
    return (f"Quellenliste:\n{src}\n\nQuelltexte:\n{texts}\n\nAbschnitt (Quellen: {', '.join(seg.get('refs') or []) or 'keine'}):\n"
            f"{seg.get('text', '')}\n\n{verdict}")


class RevisedPart(BaseModel):
    text: str
    refs: list[str] = Field(default_factory=list, description="Quellen-IDs der Aussagen in diesem Teil")


def revise_prompts(r: dict, target: str, action: str) -> tuple[str, str, type[BaseModel]]:
    """target: hook | outro | seg:N | all → (system, user, Schema)."""
    import json

    cur = {"hook": r.get("hook", ""), "segments": [{"text": s.get("text", ""), "refs": s.get("refs", []), "card": s.get("card")} for s in r.get("segments") or []],
           "outro": r.get("outro", "")}
    user = (r.get("material") or "") + "\n\nAktuelles Skript (JSON):\n" + json.dumps(cur, ensure_ascii=False, indent=1)
    if target == "all":
        user += "\n\nÜberarbeite das ganze Skript (hook, segments, outro). Segmente behalten ihr Feld „card“."
        return REVISE_SYSTEM.format(action=REVISE_ACTIONS[action]), user, ScriptOut
    label = {"hook": "den Einstieg (hook)", "outro": "den Schluss (outro)"}.get(target) or f"Segment {int(target.split(':')[1]) + 1}"
    user += f"\n\nÜberarbeite nur {label}. Gib nur den neuen Text dieses Teils und seine Quellen-IDs zurück."
    return REVISE_SYSTEM.format(action=REVISE_ACTIONS[action]), user, RevisedPart


def apply_revision(r: dict, target: str, parsed: BaseModel) -> dict:
    known = set((r.get("sources") or {}).keys())
    r = dict(r)
    if target == "all":
        d = parsed.model_dump()
        old = r.get("segments") or []
        segs = []
        for i, s in enumerate(d["segments"]):
            card = s.get("card") if s.get("card") is not None else (old[i].get("card") if i < len(old) else None)
            segs.append({"text": s["text"], "refs": [x for x in s.get("refs") or [] if x in known], "card": card})
        r.update(hook=d["hook"], outro=d["outro"], segments=segs)
    elif target in ("hook", "outro"):
        r[target] = parsed.text
    else:
        i = int(target.split(":")[1])
        segs = [dict(s) for s in r.get("segments") or []]
        segs[i] = {**segs[i], "text": parsed.text, "refs": [x for x in parsed.refs if x in known] or segs[i].get("refs", [])}
        r["segments"] = segs
    return r


# ---------------------------------------------------------------- Längenkontrolle
class ScriptOut(BaseModel):
    hook: str
    segments: list[Segment]
    outro: str


SHORTEN_MODEL = "claude-haiku-5-5"
SHORTEN_SYSTEM = """Du kürzt ein Sprechskript für ein kurzes Nachrichtenvideo auf höchstens {words} Wörter (hook + segments + outro zusammen).
Regeln:
- Keine neuen Aussagen, Zahlen oder Namen hinzufügen; nur kürzen, zusammenfassen oder weniger Wichtiges weglassen.
- Einschränkungen und Urheberangaben („laut …“, „nach Angaben von …“) bleiben erhalten, ebenso Daten.
- Jedes Segment behält die Quellen-IDs (refs) der Aussagen, die es noch enthält; ein gestrichenes Segment fällt ganz weg.
- Ton und Stil bleiben gleich. Schreibe auf Deutsch."""


def shorten_prompts(out: dict, seconds: int) -> tuple[str, str]:
    import json

    words = target_words(seconds)
    cur = {"hook": out.get("hook", ""), "segments": out.get("segments", []), "outro": out.get("outro", "")}
    user = f"Aktuell {word_count(out)} Wörter, Ziel höchstens {words}.\n\nSkript (JSON):\n" + json.dumps(cur, ensure_ascii=False, indent=1)
    return SHORTEN_SYSTEM.format(words=words), user


def too_long(out: dict, seconds: int) -> bool:
    return word_count(out) > target_words(seconds) * 1.08


TRACKING = re.compile(r"^(utm_\w+|maca|ref|fbclid|gclid|wt_\w+|at_\w+|xtor)$", re.I)


def clean_url(url: str | None) -> str | None:
    """Tracking-Parameter entfernen (Links in Videobeschreibungen sollen sauber sein)."""
    if not url or "?" not in url:
        return url
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    u = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not TRACKING.match(k)]
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), u.fragment))


def _de(iso: str | None) -> str | None:
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}" if iso and len(iso) >= 10 else None


def description(out: dict, sources: dict[str, dict]) -> str:
    """Text für die Videobeschreibung: Kurzfassung + Quellenliste (nur tatsächlich verwendete Quellen)."""
    used = []
    for seg in out.get("segments", []):
        used += seg.get("refs", [])
    for c in out.get("cards", []):
        used += c.get("refs", [])
    used = [u for u in dict.fromkeys(used) if u in sources]
    lines = [out.get("hook", ""), ""]
    marks = chapter_marks(out)
    if marks:
        lines += ["Kapitel:", *marks, ""]
    lines.append("Quellen:")
    for u in used:
        v = sources[u]
        url = clean_url(v.get("url"))
        lines.append(f"• {v['name']}: {v.get('title') or ''}" + (f" ({_de(v.get('date'))})" if v.get("date") else "") + (f" {url}" if url else ""))
    from app.creator.images import credit_line, used_images

    imgs = used_images((out.get("storyboard") or {}).get("beats") or [])
    if imgs:
        lines += ["", "Bildnachweis:", *(f"• {credit_line(i)}" for i in imgs)]
    if out.get("hashtags"):
        lines += ["", " ".join("#" + h.lstrip("#").replace(" ", "") for h in out["hashtags"])]
    return "\n".join(lines).strip()


def _de_iso(iso: str | None) -> str | None:
    return _de(iso[:10]) if iso else None


def claim_text(claim: str) -> str:
    """Behauptung ohne Herkunftsangabe/Links und ohne äußere Anführungszeichen (die setzen Karte und Video selbst)."""
    c = re.sub(r"\(Herkunft[^)]*\)", "", claim or "")
    c = re.sub(r"https?://\S+", "", c)
    c = re.sub(r"\s+", " ", c).strip()
    return c.strip("„“\"”'‚‘ ").strip()


def complete_sentences(text: str) -> str:
    """Abgeschnittenen letzten Satz (ohne Satzzeichen) entfernen, sofern davor ein ganzer Satz steht."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t or t.endswith((".", "!", "?", "…", "“", "\"", ")")):
        return t
    m = list(re.finditer(r"[.!?…](?=\s)", t))
    return t[: m[-1].end()] if m else t


def deck(r: dict) -> list[dict]:
    """Carousel: Titelkarte, ggf. Urteilskarte (Behauptungsprüfung), Faktenkarten, Abschlusskarte – je mit Alt-Text."""
    srcs = r.get("sources") or {}

    def names(refs: list[str]) -> list[str]:
        out = []
        for ref in refs or []:
            v = srcs.get(ref)
            if v:
                out.append(v["name"] + (f", {_de(v['date'])}" if v.get("date") else ""))
        return list(dict.fromkeys(out))

    label = "FAKTENCHECK" if r.get("verdict") else ("HINTERGRUND" if len(r.get("chapters") or []) > 1 else "KURZ ERKLÄRT")
    slides: list[dict] = [{"type": "cover", "label": label, "title": r.get("title", ""), "hook": r.get("hook", "")}]
    if r.get("verdict"):
        v = r["verdict"]
        used = [ref for seg in r.get("segments") or [] for ref in seg.get("refs") or []]
        slides.append({"type": "verdict", "claim": claim_text(v.get("claim", "")), "rating": v.get("rating", ""),
                       "summary": complete_sentences(v.get("summary", "")), "sources": names(used)[:3]})
    for i, c in enumerate(r.get("cards") or []):
        slides.append({"type": "fact", **c, "card": i, "sources": names(c.get("refs") or [])})
    # nur echte offene Punkte – der Prüfhinweis (caveat) ist eine interne Anweisung, nichts zum Veröffentlichen
    points = [p for p in r.get("open_points") or [] if p.strip()]
    all_refs = [ref for seg in r.get("segments") or [] for ref in seg.get("refs") or []] + \
        [ref for c in r.get("cards") or [] for ref in c.get("refs") or []]
    slides.append({"type": "end", "points": points[:3], "sources": names(all_refs)})
    stand = _de_iso(r.get("stand"))
    for n, s in enumerate(slides, 1):
        s["alt"] = alt_text(s, n, len(slides), stand)
    return slides


def alt_text(s: dict, n: int, total: int, stand: str | None) -> str:
    """Bildbeschreibung für Screenreader (Instagram „Alternativtext“)."""
    tail = f" Stand: {stand}." if stand else ""
    if s["type"] == "cover":
        return f"Titelkarte {n} von {total}: {s.get('title', '')}. {s.get('hook', '')}".strip() + tail
    if s["type"] == "verdict":
        return f"Karte {n} von {total}: Behauptung „{s.get('claim', '')}“ – Einordnung: {s.get('rating', '')}. {s.get('summary', '')}".strip() + tail
    if s["type"] == "end":
        if s.get("points"):
            return f"Abschlusskarte {n} von {total}: Was noch offen ist: " + " ".join(s["points"]) + " Quellen in der Beschreibung." + tail
        return f"Abschlusskarte {n} von {total}: Quellen: " + "; ".join(s.get("sources") or []) + "." + tail
    label = {"belegt": "Belegt", "umstritten": "Umstritten", "unklar": "Unklar", "meinung": "Meinung"}.get(s.get("status", ""), "")
    parts = [f"Faktenkarte {n} von {total}, {label}:", (s.get("big") + ".") if s.get("big") else "", s.get("text", "")]
    if s.get("by") and s.get("status") in ("umstritten", "meinung"):
        parts.append(f"– {s['by']}.")
    if s.get("bars"):
        parts.append("Balken: " + "; ".join(f"{b.get('label')}: {b.get('shown') or b.get('value')}" for b in s["bars"]) + ".")
    if s.get("sources"):
        parts.append("Quelle: " + "; ".join(s["sources"]) + ".")
    return " ".join(p for p in parts if p) + tail


def script_text(out: dict, with_refs: bool = False, sources: dict | None = None) -> str:
    parts = [out.get("hook", "")]
    for seg in out.get("segments", []):
        t = seg.get("text", "")
        if with_refs and seg.get("refs") and sources:
            t += " [" + ", ".join(sources[r]["name"] for r in seg["refs"] if r in sources) + "]"
        parts.append(t)
    parts.append(out.get("outro", ""))
    return "\n\n".join(p for p in parts if p)


def word_count(out: dict) -> int:
    return len(script_text(out).split())


# ---------------------------------------------------------------- Ablaufplan, Untertitel, Plattform-Texte
def plan(out: dict) -> list[dict]:
    """Zeitplan je Abschnitt (Sprechtempo WORDS_PER_SECOND) mit der einzublendenden Karte."""
    parts = [("hook", out.get("hook", ""), None)]
    segs = out.get("segments") or []
    parts += [(f"seg{i}", s.get("text", ""), s.get("card")) for i, s in enumerate(segs)]
    parts.append(("outro", out.get("outro", ""), None))
    n_cards = len(out.get("cards") or [])
    t, rows = 0.0, []
    for key, text, card in parts:
        if not text.strip():
            continue
        dur = len(text.split()) / WORDS_PER_SECOND
        row = {"part": key, "text": text, "start": round(t, 1), "end": round(t + dur, 1),
               "card": card if isinstance(card, int) and 1 <= card <= n_cards else None}
        if key.startswith("seg") and isinstance(segs[int(key[3:])].get("chapter"), int):
            row["chapter"] = segs[int(key[3:])]["chapter"]
        rows.append(row)
        t += dur
    return rows


def _mmss(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def chapter_marks(out: dict) -> list[str]:
    """YouTube-Kapitelmarken („0:00 Einstieg“) aus dem Ablaufplan (geschätzte Zeiten; mit fertigem Video genauer:
    video[16x9].chapters). YouTube verlangt: erste Marke 0:00, mindestens drei, je mindestens 10 Sekunden."""
    chs = out.get("chapters") or []
    if len(chs) < 2:
        return []
    marks, seen = [("0:00", "Einstieg")], set()
    for row in plan(out):
        c = row.get("chapter")
        if isinstance(c, int) and c not in seen and c < len(chs):
            seen.add(c)
            marks.append((_mmss(row["start"]), chs[c].get("title", f"Kapitel {c + 1}")))
    return [f"{a} {b}" for a, b in marks] if len(marks) >= 3 else []


def _ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(out: dict, max_chars: int = 42) -> str:
    """Untertitel (SRT) mit geschätzten Zeiten: höchstens zwei Zeilen à max_chars, getrennt an Satz- und Wortgrenzen."""
    cues: list[tuple[float, float, str]] = []
    for row in plan(out):
        words = row["text"].split()
        if not words:
            continue
        per = (row["end"] - row["start"]) / len(words)
        chunk: list[str] = []
        start_i = 0
        for i, w in enumerate(words):
            cand = " ".join(chunk + [w])
            if chunk and len(cand) > 2 * max_chars:
                cues.append((row["start"] + start_i * per, row["start"] + i * per, " ".join(chunk)))
                chunk, start_i = [], i
            chunk.append(w)
            if w.endswith((".", "?", "!", ":")) and len(" ".join(chunk)) > max_chars * 0.6:
                cues.append((row["start"] + start_i * per, row["start"] + (i + 1) * per, " ".join(chunk)))
                chunk, start_i = [], i + 1
        if chunk:
            cues.append((row["start"] + start_i * per, row["end"], " ".join(chunk)))
    lines = []
    for n, (a, b, txt) in enumerate(cues, 1):
        if len(txt) > max_chars:  # auf zwei Zeilen verteilen, an der Wortgrenze nahe der Mitte
            ws, best = txt.split(), None
            for k in range(1, len(ws)):
                l1, l2 = " ".join(ws[:k]), " ".join(ws[k:])
                score = max(len(l1), len(l2))
                if best is None or score < best[0]:
                    best = (score, l1 + "\n" + l2)
            txt = best[1]
        lines.append(f"{n}\n{_ts(a)} --> {_ts(b)}\n{txt}\n")
    return "\n".join(lines)


def used_sources(out: dict, sources: dict) -> list[str]:
    used = [r for seg in out.get("segments") or [] for r in seg.get("refs") or []]
    used += [r for c in out.get("cards") or [] for r in c.get("refs") or []]
    return [u for u in dict.fromkeys(used) if u in sources]


LIMITS = {"tiktok": 4000, "instagram": 2200, "youtube": 5000}


def platform_texts(out: dict, sources: dict) -> dict:
    """Beschreibungen je Plattform: YouTube mit Links; TikTok/Instagram ohne Links (dort nicht anklickbar), kompakt.
    Dazu ein kurzer Kommentar zum Anpinnen."""
    used = used_sources(out, sources)
    stand = _de_iso(out.get("stand"))
    tags = " ".join("#" + h.lstrip("#").replace(" ", "") for h in out.get("hashtags") or [])
    head = out.get("hook", "")
    compact = [f"• {sources[u]['name']}" + (f" ({_de(sources[u]['date'])})" if sources[u].get("date") else "") +
               (f": „{sources[u]['title']}“" if sources[u].get("title") else "") for u in used]
    st = f" (Stand {stand})" if stand else ""

    def fit(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[: limit - 1].rsplit("\n", 1)[0] + "\n…"

    short = "\n".join([head, "", f"Quellen{st}:", *compact, "", tags]).strip()
    yt = description(out, sources)
    if stand:
        yt = yt.replace("Quellen:", f"Quellen (Stand {stand}):", 1)
    names = list(dict.fromkeys(sources[u]["name"] for u in used))
    pin = f"📌 Quellen{st}: " + ", ".join(names[:6]) + (" u. a." if len(names) > 6 else "") + " – Liste in der Beschreibung. Hinweise auf Fehler gern hier."
    return {"tiktok": fit(short, LIMITS["tiktok"]), "instagram": fit(short, LIMITS["instagram"]), "youtube": fit(yt, LIMITS["youtube"]), "pinned": pin}


def refresh(out: dict) -> dict:
    """Abgeleitete Felder neu berechnen (nach Erzeugen und nach jeder Bearbeitung)."""
    sources = out.get("sources") or {}
    for c in out.get("cards") or []:
        if c.get("big") and not re.search(r"\d", c["big"]):
            c["big"] = ""  # Kernwert ist für Zahlen gedacht; Text gehört in die Aussage
    out["description"] = description(out, sources)
    out["script"] = script_text(out)
    out["script_with_sources"] = script_text(out, True, sources)
    out["words"] = word_count(out)
    out["seconds_est"] = round(out["words"] / WORDS_PER_SECOND)
    out["plan"] = plan(out)
    out["platforms"] = platform_texts(out, sources)
    return out


def finalize(parsed: CreatorOut | dict, m: Material) -> dict:
    out = parsed.model_dump() if isinstance(parsed, BaseModel) else dict(parsed)
    out["sources"] = m.sources
    out["material_title"] = m.title
    out["created"] = datetime.now(UTC).isoformat(timespec="seconds")
    out["stand"] = m.stand.isoformat() if m.stand else None
    out["basis"] = {"parts": m.parts, "chats": m.chats}
    out["material"] = material_text(m)
    if m.verdict:
        out["verdict"] = m.verdict
    return refresh(out)

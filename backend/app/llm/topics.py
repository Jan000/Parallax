"""Manuelle Themen-Analyse: ein frei gewähltes Thema über viele Artikel und Bubbles hinweg durchleuchten.

Ablauf: preview() sucht passende Artikel (semantisch + Volltext), stellt eine ausgewogene Auswahl je Bubble
zusammen und schätzt Tokens/Kosten je Modell (exakt per count_tokens, falls Key vorhanden). run() führt die
Analyse im Worker aus. Der Umfang bestimmt Artikelzahl, Textlänge je Artikel, Effort und Ausgabelänge.
"""

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.db.models import Article, Bubble, LlmSettings, Source, TopicAnalysis
from app.db.session import SessionLocal
from app.llm.analysis import Claim, Fact, Opinion, _map_refs
from app.llm.budget import budget_state
from app.llm.client import api_key_configured, estimate_usd, rough_input_tokens, structured_call
from app.llm.credit import credit_state
from app.llm.pricing import DEFAULT_PRICES

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Depth:
    label: str
    max_articles: int
    per_source: int
    body_chars: int
    effort: str
    max_tokens: int
    expected_output: int  # Schätzung inkl. Thinking
    description: str


DEPTHS: dict[str, Depth] = {
    "kompakt": Depth("Kompakt", 12, 1, 800, "low", 16000, 3000, "Überblick: 12 Artikel, kurze Auszüge"),
    "standard": Depth("Standard", 25, 2, 1500, "medium", 32000, 7000, "25 Artikel, mittlere Auszüge"),
    # Gründlichkeit höchstens "high": bei "max" kann der Denkprozess bei ~130k Input das gesamte
    # Ausgabekontingent aufbrauchen (12/2026: Sonnet, 64k Tokens nur Denken, kein Ergebnis).
    # Ausgabegrenze großzügig (alle 5.5-Modelle: 128k) – sie ist zugleich die garantierte Kostenobergrenze.
    "gruendlich": Depth("Gründlich", 50, 3, 3000, "high", 64000, 16000, "50 Artikel, lange Auszüge, hohe Gründlichkeit"),
    "maximal": Depth("Maximal", 100, 6, 8000, "high", 96000, 30000, "bis 100 Artikel, nahezu Volltexte, hohe Gründlichkeit"),
}

STORY_SHARE = 0.3  # Story wird übernommen, wenn ≥ 2 Treffer oder ≥ 30 % ihrer Artikel das Thema nennen
SIM_PARTIAL = 0.84  # Teiltreffer (nur einige Suchwörter) ↔ Suchbegriff
SIM_QUERY = 0.87  # Fallback ohne Volltexttreffer: Suchbegriff ↔ Artikel (kurze Begriffe sind unscharf → streng)


# ---------- Ausgabeschema ----------
class TimelineEvent(BaseModel):
    date: str = Field(description="Datum (TT.MM.JJJJ) oder Zeitraum")
    event: str
    refs: list[str]


class BubbleView(BaseModel):
    bubble: str = Field(description="Bubble-Slug")
    summary: str = Field(description="Wie diese Bubble das Thema insgesamt darstellt")
    emphasis: str = Field(description="Was sie betont")
    omissions: str = Field(description="Was sie auffällig weglässt oder kaum erwähnt")
    tone: str
    wording: list[str] = Field(description="Charakteristische Formulierungen wörtlich aus den Artikeln")
    refs: list[str]


class Blindspot(BaseModel):
    text: str = Field(description="Aspekt, der in bestimmten Bubbles fehlt")
    missing_in: list[str] = Field(description="Bubble-Slugs, in denen der Aspekt fehlt")
    refs: list[str]


class TopicAnalysisOut(BaseModel):
    title: str = Field(description="Neutrale Überschrift für das Thema, max. 90 Zeichen")
    overview: str = Field(description="Neutraler Überblick (3–6 Sätze)")
    current_state: str = Field(description="Aktueller Stand zum Ende des Zeitraums")
    timeline: list[TimelineEvent]
    facts: list[Fact]
    claims: list[Claim]
    opinions: list[Opinion]
    bubble_views: list[BubbleView]
    blindspots: list[Blindspot]
    open_questions: list[str] = Field(description="Offene, ungeklärte Fragen")
    missing_context: str = Field(description="Wichtiger Kontext, der in der Berichterstattung insgesamt fehlt; leer wenn nichts")


SYSTEM_PROMPT = """Du bist ein unparteiischer Nachrichtenanalyst. Du erhältst eine Auswahl von Artikeln verschiedener Medien zu einem Thema über einen Zeitraum. Jeder Artikel gehört zu einer Medien-Bubble (politisch-publizistisches Spektrum).

Erstelle ein gründliches, neutrales Lagebild, das Fakten von Behauptungen, Meinungen und Framing trennt:

- Stütze dich ausschließlich auf die gelieferten Artikel; ergänze kein Wissen von außen. Was nur eine Quelle berichtet oder sich widerspricht, ist eine Behauptung.
- „Fakten“: von mehreren unabhängigen Quellen übereinstimmend berichtet oder aus Primärquellen (Behörden, Gerichte, Statistik, offizielle Mitteilungen).
- „Behauptungen“: zugeschrieben, unbestätigt oder umstritten – immer mit Urheber.
- „Meinungen“: Wertungen und Kommentare – mit Urheber.
- Zuschreibung genau: Jede Behauptung und Meinung gehört zu dem Urheber, der sie in den genannten Artikeln äußert. Sagen mehrere Personen Ähnliches, fasse nur den wirklich gemeinsamen Kern zusammen oder nenne sie einzeln mit ihrer eigenen Formulierung – schreibe keiner Person zu, was nur eine andere gesagt hat. Verweise nur auf Artikel, in denen genau diese Aussage steht.
- Wertungen nicht verschärfen oder abschwächen: Übernimm die Stärke der Formulierung aus der Quelle (aus „überzogen“ wird nicht „falsch“), Einschränkungen bleiben erhalten. Anführungszeichen nur für Formulierungen, die wörtlich so im Artikel stehen.
- Zeitleiste: die wichtigsten Ereignisse chronologisch, mit Datum. Relative Angaben („gestern“, „am Donnerstag“) löst du mit dem Veröffentlichungsdatum des jeweiligen Artikels auf; lässt sich kein Tag ermitteln, nenne den Zeitraum („Anfang Dezember“) statt eines geschätzten Datums. Nenne nur Details (Ort, Beteiligte, Inhalte), die in den genannten Artikeln stehen.
- Bubble-Sichten: Beschreibe für jede vertretene Bubble sachlich Darstellung, Schwerpunkte, Auslassungen und Tonfall; zitiere typische Formulierungen wörtlich. Bewerte keine Bubble als besser oder schlechter.
- Blindspots: Aspekte, die in einigen Bubbles vorkommen, in anderen aber fehlen.
- Manche Artikel liegen nur als Teaser vor (gekennzeichnet); schließe daraus nicht auf weggelassene Inhalte.
- Verweise auf Artikel nur über deren Kurz-IDs (A1, A2, …). Erfinde keine IDs, Links, Zahlen oder Zitate.
- Schreibe auf Deutsch, auch bei fremdsprachigen Artikeln. Je mehr Artikel vorliegen, desto detaillierter darf das Lagebild sein; bleibe aber präzise und ohne Wiederholungen."""


_STOP = {"der", "die", "das", "und", "oder", "in", "im", "am", "an", "auf", "zu", "zum", "zur", "von", "vom", "mit", "für", "über",
         "ein", "eine", "einen", "the", "of", "and", "to", "on", "for", "des", "den", "dem", "bei", "nach", "aus", "um", "wie", "was"}


def prefix_tsquery(query: str, op: str = "&") -> str | None:
    """'Krieg in der Ukraine' -> 'krieg:* & ukraine:*' (Präfix trifft deutsche Komposita wie Wehrdienst|reform)."""
    import re

    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) >= 3 and w not in _STOP]
    return f" {op} ".join(f"{w}:*" for w in words[:6]) or None


async def _fts(s, tsq: str, since: datetime, limit: int) -> list[int]:
    return list(
        (
            await s.execute(
                text(
                    """SELECT a.id FROM articles a
                       WHERE a.tsv @@ to_tsquery('simple', :q) AND a.state <> 'duplicate' AND a.embedding IS NOT NULL
                         AND coalesce(a.published_at, a.fetched_at) >= :since
                       LIMIT :lim"""
                ),
                {"q": tsq, "since": since, "lim": limit},
            )
        ).scalars()
    )


async def find_articles(s, query: str, days: int, limit: int = 400) -> list[tuple[Article, str, str, str, float]]:
    """Volltext (Präfix) + semantische Erweiterung; liefert (Artikel, Quelle, Bubble-Name, Bubble-Slug, Score).

    Mit Volltexttreffern: Treffer + alle Artikel der Storys, in denen das Thema relevant vorkommt.
    Ohne Treffer: semantische Suche mit dem Suchbegriff und strenger Schwelle SIM_QUERY.
    """
    since = datetime.now(UTC) - timedelta(days=days)
    tsq = prefix_tsquery(query)
    fts_ids: list[int] = await _fts(s, tsq, since, limit) if tsq else []
    or_q = prefix_tsquery(query, "|")
    if len(fts_ids) < 5 and or_q and or_q != tsq:
        # Wenige UND-Treffer: Teiltreffer zulassen, wenn sie semantisch zum Suchbegriff passen
        from app.nlp.enrich import embed_texts

        partial = [i for i in await _fts(s, or_q, since, limit) if i not in fts_ids]
        if partial:
            q_emb = str((await asyncio.to_thread(embed_texts, [query]))[0])
            ok = (
                await s.execute(
                    text("SELECT id FROM articles WHERE id = ANY(:ids) AND 1 - (embedding <=> CAST(:emb AS vector)) >= :th"),
                    {"ids": partial, "emb": q_emb, "th": SIM_PARTIAL},
                )
            ).scalars()
            fts_ids += list(ok)
    score: dict[int, float] = {i: 1.0 for i in fts_ids}
    if fts_ids:
        # Story-Erweiterung: Storys, in denen das Thema einen relevanten Anteil hat, kommen komplett dazu
        # (z. B. englische Artikel ohne deutsches Suchwort). Das Clustering ist präziser als ein Themenprofil.
        stories = (
            await s.execute(
                text(
                    """SELECT a.story_id, count(*) AS hits, st.article_count
                       FROM articles a JOIN stories st ON st.id = a.story_id AND st.status = 'active'
                       WHERE a.id = ANY(:ids) GROUP BY a.story_id, st.article_count"""
                ),
                {"ids": fts_ids},
            )
        ).all()
        keep = {r.story_id: r.hits / max(r.article_count, 1) for r in stories if r.hits >= 2 or r.hits / max(r.article_count, 1) >= STORY_SHARE}
        if keep:
            rows = (
                await s.execute(
                    text(
                        """SELECT id, story_id FROM articles
                           WHERE story_id = ANY(:sids) AND state <> 'duplicate'
                             AND coalesce(published_at, fetched_at) >= :since"""
                    ),
                    {"sids": list(keep), "since": since},
                )
            ).all()
            for r in rows:
                score.setdefault(r.id, 0.8 + 0.15 * keep[r.story_id])
    else:
        from app.nlp.enrich import embed_texts

        probe = str((await asyncio.to_thread(embed_texts, [query]))[0])
        await s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        await s.execute(text("SET LOCAL hnsw.ef_search = 400"))
        sem = (
            await s.execute(
                text(
                    """SELECT a.id, 1 - (a.embedding <=> CAST(:emb AS vector)) AS sim
                       FROM articles a
                       WHERE a.embedding IS NOT NULL AND a.state <> 'duplicate'
                         AND coalesce(a.published_at, a.fetched_at) >= :since
                       ORDER BY a.embedding <=> CAST(:emb AS vector)
                       LIMIT :lim"""
                ),
                {"emb": probe, "since": since, "lim": limit},
            )
        ).all()
        score = {r.id: float(r.sim) for r in sem if r.sim >= SIM_QUERY}
    if not score:
        return []
    full = (
        await s.execute(
            select(Article, Source.name, Bubble.name, Bubble.slug)
            .join(Source, Source.id == Article.source_id)
            .join(Bubble, Bubble.id == Source.bubble_id)
            .where(Article.id.in_(list(score)))
        )
    ).all()
    return [(a, sn, bn, bs, score[a.id]) for a, sn, bn, bs in full]


def balanced_selection(found: list[tuple], depth: Depth) -> list[tuple]:
    """Round-Robin über Bubbles nach Relevanz; max. per_source Artikel je Quelle; Volltexte bevorzugt."""
    by_bubble: dict[str, list] = defaultdict(list)
    for r in sorted(found, key=lambda r: (-(r[4] + (0.02 if not r[0].is_teaser_only else 0)))):
        by_bubble[r[3]].append(r)
    per_source: dict[int, int] = defaultdict(int)
    picked: list[tuple] = []
    idx = {b: 0 for b in by_bubble}
    while len(picked) < depth.max_articles:
        progressed = False
        for b, lst in by_bubble.items():
            while idx[b] < len(lst):
                r = lst[idx[b]]
                idx[b] += 1
                if per_source[r[0].source_id] < depth.per_source:
                    picked.append(r)
                    per_source[r[0].source_id] += 1
                    progressed = True
                    break
            if len(picked) >= depth.max_articles:
                break
        if not progressed:
            break
    return sorted(picked, key=lambda r: r[0].published_at or r[0].fetched_at)


def build_prompt(query: str, days: int, picked: list[tuple], bubbles: list[Bubble], depth: Depth) -> tuple[str, dict[str, int]]:
    ref_map: dict[str, int] = {}
    parts = [f"Thema: {query}", f"Zeitraum: letzte {days} Tage", "", "Bubbles (Slug – Name):"]
    parts += [f"- {b.slug} – {b.name}" for b in bubbles]
    parts.append("\nArtikel (chronologisch):")
    for i, (a, src_name, _bn, bslug, _score) in enumerate(picked, 1):
        ref = f"A{i}"
        ref_map[ref] = a.id
        when = (a.published_at or a.fetched_at).strftime("%d.%m.%Y %H:%M")
        body = (a.body_text or "")[: depth.body_chars]
        parts.append(
            f"\n[{ref}] {src_name} | Bubble: {bslug} | {when}{' | NUR TEASER' if a.is_teaser_only else ''}\n"
            f"Titel: {a.title}\n" + (f"Vorspann: {a.lead}\n" if a.lead else "") + (f"Text: {body}\n" if body else "")
        )
    return "\n".join(parts), ref_map


async def preview(query: str, days: int, depth_key: str) -> dict:
    """Artikelauswahl + Kostenangebot je Modell (Eingabe exakt, Ausgabe aus Historie, Obergrenze per max_tokens)."""
    from app.llm.quote import quote_models

    depth = DEPTHS[depth_key]
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        bubbles = list((await s.scalars(select(Bubble).order_by(Bubble.sort))).all())
        found = await find_articles(s, query, days)
        picked = balanced_selection(found, depth)
        user, _ = build_prompt(query, days, picked, bubbles, depth)
        quotes = (
            await quote_models(
                s, cfg, list(DEFAULT_PRICES), system=SYSTEM_PROMPT, user=user, schema=TopicAnalysisOut, purpose="topic_analysis",
                default_output=depth.expected_output, max_tokens=depth.max_tokens, depth=depth_key,
            )
            if picked
            else []
        )
        credit = await credit_state(s, cfg)
        budget = await budget_state(s, cfg)
        rest = max(min(budget.daily_budget - budget.spent_day, budget.monthly_budget - budget.spent_month), Decimal(0))
        bubble_counts: dict[str, int] = defaultdict(int)
        for r in picked:
            bubble_counts[r[3]] += 1
        return {
            "query": query,
            "days": days,
            "depth": depth_key,
            "default_model": cfg.primary_model,
            "found_articles": len(found),
            "selected_articles": len(picked),
            "sources": len({r[0].source_id for r in picked}),
            "bubbles": dict(bubble_counts),
            "teaser_only": sum(1 for r in picked if r[0].is_teaser_only),
            "quotes": [
                {**q.dict(), "credit_ok": credit.allows(Decimal(str(q.max_usd))), "within_budget": budget.level != "blocked" and Decimal(str(q.expected_eur)) <= rest}
                for q in quotes
            ],
            "credit_remaining_usd": float(credit.remaining_usd) if credit.remaining_usd is not None else None,
            "credit_configured": credit.configured,
            "budget_remaining_eur": float(rest),
            "api_key_configured": api_key_configured(),
        }


async def create(query: str, days: int, depth_key: str, model: str, override_budget: bool, favorite_id: int | None = None) -> TopicAnalysis:
    async with SessionLocal() as s:
        ta = TopicAnalysis(
            query=query, days=days, depth=depth_key, model=model, status="queued", stats={"override_budget": override_budget}, favorite_id=favorite_id
        )
        s.add(ta)
        await s.commit()
        await s.refresh(ta)
        return ta


async def run(topic_id: int) -> None:
    async with SessionLocal() as s:
        ta = await s.get(TopicAnalysis, topic_id)
        if ta is None or ta.status not in ("queued", "error"):
            return
        ta.status = "running"
        await s.commit()
        cfg = await s.get(LlmSettings, 1)
        depth = DEPTHS[ta.depth]
        bubbles = list((await s.scalars(select(Bubble).order_by(Bubble.sort))).all())
        picked = balanced_selection(await find_articles(s, ta.query, ta.days), depth)
        if not picked:
            ta.status, ta.error, ta.finished_at = "error", "Keine passenden Artikel im Zeitraum gefunden", datetime.now(UTC)
            await s.commit()
            return
        user, ref_map = build_prompt(ta.query, ta.days, picked, bubbles, depth)
        ta.article_ids = list(ref_map.values())
        ta.stats = {**ta.stats, "selected_articles": len(picked), "sources": len({r[0].source_id for r in picked})}
        from app.llm.quote import expected_output

        exp_out, _ = await expected_output(s, "topic_analysis", ta.model, ta.depth, depth.expected_output)
        ta.est_cost_eur = estimate_usd(cfg, ta.model, rough_input_tokens(SYSTEM_PROMPT, user), exp_out) * cfg.usd_eur_rate
        res = await structured_call(
            s,
            cfg,
            system=SYSTEM_PROMPT,
            user=user,
            schema=TopicAnalysisOut,
            purpose="topic_analysis",
            ref_id=ta.id,
            model=ta.model,
            max_tokens=depth.max_tokens,
            effort=depth.effort,
            expected_output_tokens=exp_out,
            budget_mode="ignore" if ta.stats.get("override_budget") else "enforce",
        )
        ta.usage_id, ta.cost_eur, ta.finished_at = res.usage_id, res.cost_eur, datetime.now(UTC)
        ta.thinking = res.thinking
        data = res.parsed.model_dump() if res.status == "ok" and res.parsed else res.partial
        if data and (res.status == "ok" or any(data.get(k) for k in ("overview", "facts", "timeline"))):
            slugs = {b.slug for b in bubbles}
            ta.model = res.model or ta.model
            ta.result = {
                "title": (data.get("title") or ta.query).strip(),
                "overview": (data.get("overview") or "").strip(),
                "current_state": (data.get("current_state") or "").strip(),
                "timeline": _map_refs(data.get("timeline") or [], ref_map),
                "facts": _map_refs(data.get("facts") or [], ref_map),
                "claims": _map_refs(data.get("claims") or [], ref_map),
                "opinions": _map_refs(data.get("opinions") or [], ref_map),
                "bubble_views": [v for v in _map_refs(data.get("bubble_views") or [], ref_map) if v.get("bubble") in slugs],
                "blindspots": [
                    {**b, "missing_in": [x for x in b.get("missing_in", []) if x in slugs]} for b in _map_refs(data.get("blindspots") or [], ref_map)
                ],
                "open_questions": [q for q in data.get("open_questions") or [] if isinstance(q, str)],
                "missing_context": (data.get("missing_context") or "").strip() or None,
            }
            ta.status = "done"
            if res.status != "ok":  # abgebrochen, aber Teilergebnis gerettet
                ta.result["incomplete"] = True
                ta.error = f"Unvollständig: {res.detail}. Gezeigt wird der fertig geschriebene Teil."
        else:
            ta.status = "blocked" if res.status == "blocked" else "error"
            ta.error = res.detail
        await s.commit()
        if ta.status == "done" and cfg.verify_enabled:
            from app.llm.analysis import queue_verification

            await queue_verification("topic", ta.id)


# ---------- Vorschläge ----------
_LONGRUN_STOP = {"deutschland", "germany", "österreich", "schweiz", "partei", "parteien", "regierung", "bundesregierung", "land",
                 "staat", "stadt", "polizei", "welt", "europa", "bund", "länder", "bundesländer"}


def _dedupe_entities(ents: list[str]) -> list[str]:
    """Artikel abschneiden ('die Grünen' → 'Grünen'), Wortformen zusammenfassen ('Grüne'/'Grünen'),
    Teilnamen entfernen ('Huang' bei 'Jensen Huang')."""
    import re

    cleaned = [re.sub(r"^(die|der|das|den|dem|the)\s+", "", e, flags=re.I).strip() for e in ents]
    keep: list[str] = []
    for e in cleaned:
        l = e.lower()
        if any(l != o.lower() and l in o.lower().split() for o in cleaned):
            continue
        if any(k.lower().startswith(l) or l.startswith(k.lower()) for k in keep if abs(len(k) - len(l)) <= 2):
            continue
        keep.append(e)
    return keep


async def _best_query(s, st, generic: set[str]) -> str | None:
    """Wählt aus den Top-Entitäten der Story die Kombination (Paar oder einzeln), die den größten Anteil
    ihrer Artikel per Volltext trifft – so ist der Suchbegriff garantiert repräsentativ."""
    from itertools import combinations

    ents = _dedupe_entities([e for e in st.top_entities if e.lower() not in generic and len(e) > 2])[:5]
    if not ents:
        return None
    import math

    cands = [" ".join(p) for p in combinations(ents, 2)] + ents
    since = datetime.now(UTC) - timedelta(days=7)
    total = await s.scalar(text("SELECT count(*) FROM articles WHERE fetched_at >= :since"), {"since": since}) or 1
    best, best_score = None, 0.0
    for c in cands:
        tsq = prefix_tsquery(c)
        if not tsq:
            continue
        row = (
            await s.execute(
                text(
                    """SELECT avg((tsv @@ to_tsquery('simple', :q))::int) FILTER (WHERE story_id = :sid) AS cov,
                              count(*) FILTER (WHERE tsv @@ to_tsquery('simple', :q)) AS df
                       FROM articles WHERE fetched_at >= :since OR story_id = :sid"""
                ),
                {"q": tsq, "sid": st.id, "since": since},
            )
        ).one()
        cov, df = float(row.cov or 0), int(row.df or 0)
        if cov < 0.35 or df == 0:
            continue
        # repräsentativ für die Story (cov) UND spezifisch im Gesamtbestand (idf)
        score = cov * math.log(1 + total / df)
        if score > best_score:
            best, best_score = c, score
    return best
_SUGGEST_CACHE: dict[str, tuple[float, list[dict]]] = {}
SUGGEST_TTL = 600.0


async def suggestions(limit_current: int = 8, limit_longrun: int = 6) -> list[dict]:
    """Analyse-Vorschläge: aktuelle Top-Storys (3 Tage) und Dauerthemen (30 Tage, meistgenannte Namen/Orte)."""
    import time

    cached = _SUGGEST_CACHE.get("all")
    if cached and time.monotonic() - cached[0] < SUGGEST_TTL:
        return cached[1]
    from app.db.models import Story, StoryAnalysis

    now = datetime.now(UTC)
    out: list[dict] = []
    seen: set[str] = set()
    async with SessionLocal() as s:
        # Entitäten, die in sehr vielen Storys vorkommen (z. B. "Deutschland"), taugen nicht als Suchbegriff
        ent_rows = (
            await s.execute(
                text(
                    """SELECT lower(e) AS e, count(*) AS n, sum(source_count) AS w,
                              min(e) AS surface
                       FROM stories, unnest(top_entities) e
                       WHERE status = 'active' AND last_updated >= :since GROUP BY lower(e)"""
                ),
                {"since": now - timedelta(days=30)},
            )
        ).all()
        n_stories = await s.scalar(text("SELECT count(*) FROM stories WHERE status='active' AND last_updated >= :since"), {"since": now - timedelta(days=30)})
        generic = {r.e for r in ent_rows if r.n > max(8, 0.03 * (n_stories or 1))}

        top = (
            await s.execute(
                select(Story)
                .where(Story.status == "active", Story.last_updated >= now - timedelta(days=3), Story.source_count >= 4)
                .order_by(Story.relevance_score.desc())
                .limit(limit_current * 3)
            )
        ).scalars().all()
        for st in top:
            q = await _best_query(s, st, generic)
            if not q or q.lower() in seen:
                continue
            headline = await s.scalar(
                select(StoryAnalysis.neutral_headline).where(StoryAnalysis.story_id == st.id).order_by(StoryAnalysis.version.desc()).limit(1)
            )
            seen.add(q.lower())
            out.append({"kind": "aktuell", "label": headline or st.title, "query": q, "days": 7, "sources": st.source_count})
            if len(out) >= limit_current:
                break

        # Dauerthemen: generische Großthemen sind hier gerade erwünscht (über 30 Tage)
        longrun = sorted(ent_rows, key=lambda r: -(r.w or 0))
        added = 0
        for r in longrun:
            if r.e in seen or r.e in _LONGRUN_STOP or len(r.e) < 3 or r.n < 5 or not r.surface[:1].isupper():
                continue
            seen.add(r.e)
            out.append({"kind": "dauerthema", "label": r.surface, "query": r.surface, "days": 30, "sources": int(r.w or 0)})
            added += 1
            if added >= limit_longrun:
                break
    _SUGGEST_CACHE["all"] = (time.monotonic(), out)
    return out

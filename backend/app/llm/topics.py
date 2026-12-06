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
from app.llm.client import CHARS_PER_TOKEN, api_key_configured, count_input_tokens, estimate_usd, structured_call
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
    "gruendlich": Depth("Gründlich", 50, 3, 3000, "high", 48000, 14000, "50 Artikel, lange Auszüge, hohe Gründlichkeit"),
    "maximal": Depth("Maximal", 100, 6, 8000, "max", 64000, 28000, "bis 100 Artikel, nahezu Volltexte, maximale Gründlichkeit"),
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
- Zeitleiste: die wichtigsten Ereignisse chronologisch, mit Datum.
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


async def preview(query: str, days: int, depth_key: str, model: str) -> dict:
    depth = DEPTHS[depth_key]
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        bubbles = list((await s.scalars(select(Bubble).order_by(Bubble.sort))).all())
        found = await find_articles(s, query, days)
        picked = balanced_selection(found, depth)
        user, _ = build_prompt(query, days, picked, bubbles, depth)
        exact = await count_input_tokens(model, SYSTEM_PROMPT, user) if picked else None
        in_tokens = exact or int((len(SYSTEM_PROMPT) + len(user)) / CHARS_PER_TOKEN)
        per_model = {
            m: float((estimate_usd(cfg, m, in_tokens, depth.expected_output) * cfg.usd_eur_rate).quantize(Decimal("0.0001"))) for m in DEFAULT_PRICES
        }
        est_usd = estimate_usd(cfg, model, in_tokens, depth.expected_output)
        est_eur = est_usd * cfg.usd_eur_rate
        credit = await credit_state(s, cfg)
        budget = await budget_state(s, cfg)
        rest_budget = min(budget.daily_budget - budget.spent_day, budget.monthly_budget - budget.spent_month)
        bubble_counts: dict[str, int] = defaultdict(int)
        for r in picked:
            bubble_counts[r[3]] += 1
        return {
            "query": query,
            "days": days,
            "depth": depth_key,
            "model": model,
            "found_articles": len(found),
            "selected_articles": len(picked),
            "sources": len({r[0].source_id for r in picked}),
            "bubbles": dict(bubble_counts),
            "teaser_only": sum(1 for r in picked if r[0].is_teaser_only),
            "input_tokens": in_tokens,
            "input_tokens_exact": exact is not None,
            "expected_output_tokens": depth.expected_output,
            "est_cost_eur": float(est_eur.quantize(Decimal("0.0001"))),
            "est_cost_usd": float(est_usd.quantize(Decimal("0.0001"))),
            "cost_per_model_eur": per_model,
            "credit_ok": credit.allows(est_usd),
            "credit_remaining_usd": float(credit.remaining_usd) if credit.remaining_usd is not None else None,
            "credit_configured": credit.configured,
            "within_budget": budget.level != "blocked" and est_eur <= rest_budget,
            "budget_remaining_eur": float(max(rest_budget, Decimal(0))),
            "api_key_configured": api_key_configured(),
        }


async def create(query: str, days: int, depth_key: str, model: str, override_budget: bool) -> TopicAnalysis:
    async with SessionLocal() as s:
        ta = TopicAnalysis(query=query, days=days, depth=depth_key, model=model, status="queued", stats={"override_budget": override_budget})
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
        ta.est_cost_eur = estimate_usd(cfg, ta.model, int((len(SYSTEM_PROMPT) + len(user)) / CHARS_PER_TOKEN), depth.expected_output) * cfg.usd_eur_rate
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
            expected_output_tokens=depth.expected_output,
            budget_mode="ignore" if ta.stats.get("override_budget") else "enforce",
        )
        ta.usage_id, ta.cost_eur, ta.finished_at = res.usage_id, res.cost_eur, datetime.now(UTC)
        if res.status == "ok":
            out: TopicAnalysisOut = res.parsed
            slugs = {b.slug for b in bubbles}
            ta.model = res.model or ta.model
            ta.result = {
                "title": out.title.strip(),
                "overview": out.overview.strip(),
                "current_state": out.current_state.strip(),
                "timeline": _map_refs(out.timeline, ref_map),
                "facts": _map_refs(out.facts, ref_map),
                "claims": _map_refs(out.claims, ref_map),
                "opinions": _map_refs(out.opinions, ref_map),
                "bubble_views": [v for v in _map_refs(out.bubble_views, ref_map) if v["bubble"] in slugs],
                "blindspots": [{**b, "missing_in": [x for x in b["missing_in"] if x in slugs]} for b in _map_refs(out.blindspots, ref_map)],
                "open_questions": out.open_questions,
                "missing_context": out.missing_context.strip() or None,
            }
            ta.status = "done"
        else:
            ta.status = "blocked" if res.status == "blocked" else "error"
            ta.error = res.detail
        await s.commit()

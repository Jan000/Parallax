"""Fakten-/Framing-Analyse einer Story per LLM.

Artikel werden im Prompt mit Kurz-IDs (A1, A2, …) referenziert; das Modell gibt nur diese IDs zurück.
Links zu Originalquellen entstehen ausschließlich aus der DB – das LLM erzeugt nie URLs.
"""

import logging
from decimal import Decimal
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Article, Bubble, FavoriteTopic, LlmSettings, Source, Story, StoryAnalysis
from app.db.session import SessionLocal
from app.llm.budget import period_starts
from app.llm.client import CallResult, api_key_configured, structured_call

log = logging.getLogger(__name__)

MAX_ARTICLES = 24  # Standard; einstellbar über llm_settings.story_max_articles
BODY_CHARS = 1500


# ---------- Ausgabeschema ----------
class Fact(BaseModel):
    text: str = Field(description="Gesicherte Tatsache, nüchtern formuliert")
    refs: list[str] = Field(description="Kurz-IDs der belegenden Artikel, z. B. ['A1','A4']")


class Claim(BaseModel):
    text: str = Field(description="Unbestätigte oder umstrittene Behauptung")
    by: str = Field(description="Wer behauptet das (Person/Institution/Medium)")
    refs: list[str]


class Opinion(BaseModel):
    text: str = Field(description="Wertung, Kommentar oder Einschätzung")
    by: str = Field(description="Wer vertritt diese Meinung")
    refs: list[str]


class Framing(BaseModel):
    bubble: str = Field(description="Bubble-Slug aus der Liste")
    emphasis: str = Field(description="Worauf legt diese Bubble den Schwerpunkt, was lässt sie weg")
    tone: str = Field(description="Tonfall in wenigen Worten")
    wording: list[str] = Field(description="Bis zu 4 charakteristische Wörter/Wendungen wörtlich aus den Artikeln")
    refs: list[str]


class StoryAnalysisOut(BaseModel):
    neutral_headline: str = Field(description="Neutrale, sachliche Überschrift ohne Clickbait, max. 90 Zeichen")
    summary: str = Field(description="2–4 Sätze neutrale Zusammenfassung des Ereignisses")
    facts: list[Fact]
    claims: list[Claim]
    opinions: list[Opinion]
    framing: list[Framing]
    missing_context: str = Field(description="Wichtiger Kontext, der in den Artikeln fehlt oder nur einseitig vorkommt; leer wenn nichts")


SYSTEM_PROMPT = """Du bist ein unparteiischer Nachrichtenanalyst. Du erhältst mehrere Artikel verschiedener Medien zum selben Ereignis. Jeder Artikel gehört zu einer Medien-Bubble (politisch-publizistisches Spektrum).

Deine Aufgabe ist es, Fakten von Behauptungen, Meinungen und Framing zu trennen, damit der Leser sich selbst ein Bild machen kann. Wichtig dabei:

- Stütze dich ausschließlich auf die gelieferten Artikel. Ergänze kein Wissen von außen; wenn etwas nur in einer Quelle steht oder sich widerspricht, ist es eine Behauptung, keine Tatsache.
- „Fakten“ sind Aussagen, die von mehreren unabhängigen Quellen übereinstimmend berichtet werden oder aus einer Primärquelle (Behörde, Gericht, Statistik, offizielle Mitteilung) stammen.
- „Behauptungen“ sind zugeschriebene, unbestätigte oder umstrittene Aussagen; nenne immer, wer sie aufstellt.
- „Meinungen“ sind Wertungen und Kommentare (auch von Journalisten); nenne, wer sie vertritt.
- Zuschreibung genau: Jede Behauptung und Meinung gehört zu dem Urheber, der sie in den genannten Artikeln äußert. Sagen mehrere Personen Ähnliches, fasse nur den wirklich gemeinsamen Kern zusammen oder nenne sie einzeln mit ihrer eigenen Formulierung – schreibe keiner Person zu, was nur eine andere gesagt hat. Verweise nur auf Artikel, in denen genau diese Aussage steht.
- Wertungen nicht verschärfen oder abschwächen: Übernimm die Stärke der Formulierung aus der Quelle (aus „überzogen“ wird nicht „falsch“), Einschränkungen bleiben erhalten. Anführungszeichen nur für Formulierungen, die wörtlich so im Artikel stehen.
- „Framing“: Beschreibe für jede vertretene Bubble sachlich, welche Aspekte sie betont, welche sie weglässt und in welchem Ton sie berichtet. Zitiere charakteristische Formulierungen wörtlich. Bewerte keine Bubble als besser oder schlechter.
- Die neutrale Überschrift beschreibt nur, was passiert ist: keine wertenden Adjektive, keine Zuspitzung, keine Frage, kein Doppelpunkt-Teaser.
- Manche Artikel liegen nur als Teaser vor (gekennzeichnet); leite daraus keine Aussagen über weggelassene Inhalte ab.
- Verweise auf Artikel nur über deren Kurz-IDs (A1, A2, …). Erfinde keine IDs und keine Links.
- Schreibe auf Deutsch, auch wenn Artikel in anderen Sprachen vorliegen. Sei knapp: höchstens 8 Fakten, 6 Behauptungen, 5 Meinungen."""


def select_articles(rows: list[tuple[Article, str, str, str]], max_articles: int = MAX_ARTICLES) -> list[tuple[Article, str, str, str]]:
    """Ausgewogene Auswahl bis max_articles Artikel, chronologisch sortiert zurückgegeben.

    - Der früheste Artikel ist immer dabei (Ausgangslage der Story).
    - Danach reihum je Bubble der jeweils neueste Artikel, Volltext vor Teaser:
      erst jede Quelle einmal, dann weitere Artikel bereits vertretener Quellen.
    So kommen alle Bubbles gleichmäßig zu Wort und auch die jüngsten Entwicklungen fließen ein.
    """
    if not rows:
        return []
    when = lambda r: r[0].published_at or r[0].fetched_at  # noqa: E731
    first = min(rows, key=lambda r: (r[0].is_teaser_only, when(r)))
    by_bubble: dict[str, list] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r[0].is_teaser_only, -when(r).timestamp())):
        if r is not first:
            by_bubble[r[3]].append(r)
    picked, seen_sources = [first], {first[0].source_id}
    for distinct in (True, False):
        progress = True
        while progress and len(picked) < max_articles:
            progress = False
            for lst in by_bubble.values():
                for i, r in enumerate(lst):
                    if not distinct or r[0].source_id not in seen_sources:
                        picked.append(lst.pop(i))
                        seen_sources.add(r[0].source_id)
                        progress = True
                        break
                if len(picked) >= max_articles:
                    break
    return sorted(picked, key=when)


def build_prompt(story: Story, picked: list[tuple[Article, str, str, str]], bubbles: list[Bubble]) -> tuple[str, dict[str, int]]:
    ref_map: dict[str, int] = {}
    parts = ["Bubbles (Slug – Name):"]
    parts += [f"- {b.slug} – {b.name}" for b in bubbles]
    parts.append("\nArtikel:")
    for i, (a, src_name, bubble_name, bubble_slug) in enumerate(picked, 1):
        ref = f"A{i}"
        ref_map[ref] = a.id
        when = (a.published_at or a.fetched_at).strftime("%d.%m.%Y %H:%M")
        body = (a.body_text or "")[:BODY_CHARS]
        parts.append(
            f"\n[{ref}] {src_name} | Bubble: {bubble_slug} | {when}{' | NUR TEASER' if a.is_teaser_only else ''}\n"
            f"Titel: {a.title}\n" + (f"Vorspann: {a.lead}\n" if a.lead else "") + (f"Text (Auszug): {body}\n" if body else "")
        )
    return "\n".join(parts), ref_map


def _map_refs(items: list, ref_map: dict[str, int]) -> list[dict]:
    """Kurz-IDs (A1 …) → Artikel-IDs; akzeptiert Pydantic-Objekte und (gerettete) dicts."""
    out = []
    for it in items:
        d = it.model_dump() if isinstance(it, BaseModel) else dict(it) if isinstance(it, dict) else None
        if d is None:
            continue
        d["article_ids"] = [ref_map[r] for r in (d.pop("refs", None) or []) if r in ref_map]
        out.append(d)
    return out


STORY_MAX_TOKENS = 8000  # gemessen ~3k Ausgabe inkl. Denkprozess; harte Obergrenze für die Kosten
STORY_DEFAULT_OUTPUT = 3000


async def _story_prompt(s, story_id: int, max_articles: int | None = None):
    """Prompt bauen; liefert zusätzlich die Gesamtzahl der Artikel der Story."""
    story = await s.get(Story, story_id)
    cfg = await s.get(LlmSettings, 1)
    bubbles = (await s.scalars(select(Bubble).order_by(Bubble.sort))).all()
    rows = (
        await s.execute(
            select(Article, Source.name, Bubble.name, Bubble.slug)
            .join(Source, Source.id == Article.source_id)
            .join(Bubble, Bubble.id == Source.bubble_id)
            .where(Article.story_id == story_id)
        )
    ).all()
    picked = select_articles([tuple(r) for r in rows], max_articles or (cfg.story_max_articles if cfg else MAX_ARTICLES))
    user, ref_map = build_prompt(story, picked, list(bubbles))
    return story, list(bubbles), user, ref_map, len(rows)


async def preview_story(story_id: int, max_articles: int | None = None) -> dict:
    """Kostenangebot je Modell für eine Story-Analyse + Guthaben-/Budgetprüfung (keine Kosten)."""
    from app.llm.budget import budget_state
    from app.llm.credit import credit_state
    from app.llm.pricing import DEFAULT_PRICES
    from app.llm.quote import quote_models

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        _story, _bubbles, user, ref_map, total = await _story_prompt(s, story_id, max_articles)
        quotes = await quote_models(
            s, cfg, list(DEFAULT_PRICES), system=SYSTEM_PROMPT, user=user, schema=StoryAnalysisOut,
            purpose="story_analysis", default_output=STORY_DEFAULT_OUTPUT, max_tokens=STORY_MAX_TOKENS,
        )
        credit = await credit_state(s, cfg)
        budget = await budget_state(s, cfg)
        rest = float(max(min(budget.daily_budget - budget.spent_day, budget.monthly_budget - budget.spent_month), Decimal(0)))
        return {
            "articles": len(ref_map),
            "articles_total": total,
            "max_articles": max_articles or cfg.story_max_articles,
            "default_max_articles": cfg.story_max_articles,
            "default_model": cfg.primary_model,
            "quotes": [
                {**q.dict(), "credit_ok": credit.allows(Decimal(str(q.max_usd))), "within_budget": budget.level != "blocked" and q.expected_eur <= rest}
                for q in quotes
            ],
            "credit_configured": credit.configured,
            "credit_remaining_usd": float(credit.remaining_usd) if credit.remaining_usd is not None else None,
            "budget_remaining_eur": rest,
            "api_key_configured": api_key_configured(),
        }


async def analyze_story(
    story_id: int,
    *,
    model: str | None = None,
    dry_run: bool = False,
    override_budget: bool = False,
    trigger: str = "manual",
    effort: str | None = None,
    favorite_id: int | None = None,
    max_articles: int | None = None,
) -> CallResult:
    from app.llm.quote import expected_output

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        story, bubbles, user, ref_map, _total = await _story_prompt(s, story_id, max_articles)
        exp_out, _ = await expected_output(s, "story_analysis", model or cfg.primary_model, None, STORY_DEFAULT_OUTPUT)
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=StoryAnalysisOut, purpose="story_analysis", ref_id=story_id,
            model=model, dry_run=dry_run, max_tokens=STORY_MAX_TOKENS, expected_output_tokens=exp_out, effort=effort,
            budget_mode="ignore" if override_budget else "auto",
        )
        if res.status == "ok" and res.parsed:
            out: StoryAnalysisOut = res.parsed
            slugs = {b.slug for b in bubbles}
            version = (await s.scalar(select(func.max(StoryAnalysis.version)).where(StoryAnalysis.story_id == story_id)) or 0) + 1
            sa_row = StoryAnalysis(
                    story_id=story_id,
                    version=version,
                    model=res.model,
                    neutral_headline=out.neutral_headline.strip(),
                    summary=out.summary.strip(),
                    facts=_map_refs(out.facts, ref_map),
                    claims=_map_refs(out.claims, ref_map),
                    opinions=_map_refs(out.opinions, ref_map),
                    framing=[f for f in _map_refs(out.framing, ref_map) if f["bubble"] in slugs],
                    missing_context=out.missing_context.strip() or None,
                    input_article_ids=list(ref_map.values()),
                    usage_id=res.usage_id,
                    trigger=trigger,
                    favorite_id=favorite_id,
                    thinking=res.thinking,
                )
            s.add(sa_row)
            story.analysis_needed = False
        await s.commit()
        if res.status == "ok" and res.parsed and cfg.verify_enabled:
            await queue_verification("story", sa_row.id)
        return res


async def queue_verification(kind: str, analysis_id: int, override_budget: bool = False) -> None:
    """Belegprüfung im Hintergrund einreihen (Fehler beim Einreihen dürfen die Analyse nicht stören)."""
    try:
        from app.jobs.tasks import run_verification

        await run_verification.defer_async(kind=kind, analysis_id=analysis_id, override_budget=override_budget)
    except Exception:
        log.exception("Belegprüfung %s %s nicht eingereiht", kind, analysis_id)


async def _needs_analysis(s: AsyncSession, cands, limit: int, reanalyze: bool) -> list[int]:
    """Aus (id, Quellen, Bubbles)-Kandidaten diejenigen ohne Analyse bzw. mit deutlicher Änderung seit der letzten."""
    out = []
    for sid, src_count, bub_count in cands:
        if limit <= 0:
            break
        last = await s.scalar(select(StoryAnalysis).where(StoryAnalysis.story_id == sid).order_by(StoryAnalysis.version.desc()).limit(1))
        if last is None:
            out.append(sid)
        elif reanalyze:
            # Re-Analyse nur bei deutlicher Änderung seit der letzten Analyse: neue Bubble oder +50 % Quellen
            then = (
                await s.execute(
                    select(func.count(func.distinct(Article.source_id)), func.count(func.distinct(Source.bubble_id)))
                    .join(Source, Source.id == Article.source_id)
                    .where(Article.story_id == sid, Article.fetched_at <= last.created_at)
                )
            ).one()
            if bub_count > then[1] or src_count >= 1.5 * max(then[0], 1):
                out.append(sid)
        if len(out) >= limit:
            break
    return out


async def stories_needing_analysis(s: AsyncSession, cfg: LlmSettings, limit: int) -> list[int]:
    """Allgemeine Automatik: Top-Storys mit genug Quellen aus genug Bubbles, ohne (aktuelle) Analyse."""
    since = datetime.now(UTC) - timedelta(hours=36)
    cands = (
        await s.execute(
            select(Story.id, Story.source_count, Story.bubble_count)
            .where(
                Story.status == "active", Story.is_top, Story.source_count >= cfg.min_sources,
                Story.bubble_count >= cfg.auto_min_bubbles, Story.last_updated >= since,
            )
            .order_by(Story.relevance_score.desc())
        )
    ).all()
    return await _needs_analysis(s, cands, limit, cfg.auto_reanalyze)


async def topic_stories_needing_analysis(s: AsyncSession, cfg: LlmSettings, fav: FavoriteTopic, limit: int) -> list[int]:
    """Themen-Automatik: alle aktuellen Storys zum Thema (nicht nur Top-Storys) mit genug Quellen."""
    from app.llm.topics import prefix_tsquery

    tsq = prefix_tsquery(fav.query)
    if not tsq:
        return []
    since = datetime.now(UTC) - timedelta(hours=36)
    matching = select(Article.story_id).where(Article.tsv.op("@@")(func.to_tsquery("simple", tsq)), Article.fetched_at >= since - timedelta(hours=36))
    cands = (
        await s.execute(
            select(Story.id, Story.source_count, Story.bubble_count)
            .where(Story.status == "active", Story.source_count >= fav.story_min_sources, Story.last_updated >= since, Story.id.in_(matching))
            .order_by(Story.relevance_score.desc())
        )
    ).all()
    return await _needs_analysis(s, cands, limit, cfg.auto_reanalyze)


async def auto_status(s: AsyncSession, cfg: LlmSettings) -> dict:
    """Stand der automatischen Analysen heute: erledigt, Kontingent, nächster Lauf, aktuelle Kandidaten."""
    from app.llm.budget import TZ
    from app.llm import schedule

    day0, _ = period_starts()
    done = await s.scalar(
        select(func.count()).select_from(StoryAnalysis).where(StoryAnalysis.created_at >= day0, StoryAnalysis.trigger == "auto")
    ) or 0
    now = datetime.now(UTC).astimezone(TZ)
    last = cfg.auto_last_run_at.astimezone(TZ) if cfg.auto_last_run_at else None
    topic_auto = await s.scalar(select(func.count()).select_from(FavoriteTopic).where(FavoriteTopic.auto_stories)) or 0
    active = cfg.enabled and (cfg.auto_enabled or topic_auto > 0)
    nxt = schedule.next_run(now, cfg.auto_from_hour, cfg.auto_to_hour, cfg.auto_interval_min, last) if active else None
    cands = await stories_needing_analysis(s, cfg, 100)
    return {
        "done_today": done,
        "per_day": cfg.top_n_per_day,
        "runs_left_today": schedule.runs_left(now, cfg.auto_from_hour, cfg.auto_to_hour, cfg.auto_interval_min),
        "next_run_at": nxt,
        "last_run_at": cfg.auto_last_run_at,
        "candidates": len(cands),
        "topics_with_auto": topic_auto,
    }


async def run_analysis_batch(force: bool = False) -> dict:
    """Wird vom Worker alle 10 Min. aufgerufen; analysiert nur, wenn laut Zeitplan ein Takt fällig ist.
    Erst Storys zu Themen mit eigener Automatik (eigenes Modell/Effort/Kontingent), dann allgemeine Top-Storys."""
    from app.llm.budget import TZ
    from app.llm import schedule

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not cfg or not cfg.enabled:
            return {"skipped": "LLM deaktiviert"}
        if not api_key_configured():
            return {"skipped": "kein API-Key"}
        favs = (await s.scalars(select(FavoriteTopic).where(FavoriteTopic.auto_stories))).all()
        if not cfg.auto_enabled and not favs:
            return {"skipped": "keine Automatik aktiv"}
        now = datetime.now(UTC).astimezone(TZ)
        last = cfg.auto_last_run_at.astimezone(TZ) if cfg.auto_last_run_at else None
        if not force and schedule.due_slot(now, cfg.auto_from_hour, cfg.auto_to_hour, cfg.auto_interval_min, last) is None:
            return {"skipped": "kein Takt fällig"}
        cfg.auto_last_run_at = datetime.now(UTC)
        day0, _ = period_starts()
        left = max(1, schedule.runs_left(now, cfg.auto_from_hour, cfg.auto_to_hour, cfg.auto_interval_min))
        plan: list[tuple[int, dict]] = []  # (story_id, analyze_story-Argumente)
        planned: set[int] = set()
        for f in favs:
            done = await s.scalar(
                select(func.count()).select_from(StoryAnalysis).where(StoryAnalysis.created_at >= day0, StoryAnalysis.favorite_id == f.id)
            ) or 0
            limit = schedule.per_run_limit(max(0, f.story_per_day - done), left, cfg.auto_per_run)
            for sid in await topic_stories_needing_analysis(s, cfg, f, limit + len(planned)):
                if sid not in planned and limit > 0:
                    plan.append((sid, {"model": f.story_model, "effort": f.story_effort, "trigger": "topic", "favorite_id": f.id}))
                    planned.add(sid)
                    limit -= 1
        room = 0
        if cfg.auto_enabled:
            done_today = await s.scalar(
                select(func.count()).select_from(StoryAnalysis).where(StoryAnalysis.created_at >= day0, StoryAnalysis.trigger == "auto")
            ) or 0
            room = max(0, cfg.top_n_per_day - done_today)
            limit = schedule.per_run_limit(room, left, cfg.auto_per_run)
            for sid in await stories_needing_analysis(s, cfg, limit + len(planned)):
                if sid not in planned and limit > 0:
                    plan.append((sid, {"trigger": "auto"}))
                    planned.add(sid)
                    limit -= 1
        await s.commit()
    results = {}
    for sid, kw in plan:
        res = await analyze_story(sid, **kw)
        results[sid] = f"{kw['trigger']}:{res.status}"
        if res.status in ("blocked", "dry_run") and not kw.get("model"):
            break  # Budget/Guthaben erschöpft bzw. kein Key → nicht weiter versuchen
    return {"analyzed": results, "room_general": room}


async def run_topic_reports() -> list[int]:
    """Fällige Lageberichte je Thema anlegen und als Job einreihen (Budget-Cap gilt, Guthaben wird geprüft)."""
    from app.llm import schedule, topics
    from app.llm.budget import TZ

    created = []
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not cfg or not cfg.enabled or not api_key_configured():
            return []
        now = datetime.now(UTC).astimezone(TZ)
        for f in (await s.scalars(select(FavoriteTopic).where(FavoriteTopic.auto_report))).all():
            last = f.report_last_at.astimezone(TZ) if f.report_last_at else None
            if not schedule.report_due(now, f.report_hour, f.report_every_h, last):
                continue
            f.report_last_at = datetime.now(UTC)
            ta = await topics.create(f.query, f.days, f.report_depth, f.report_model or cfg.primary_model, False, favorite_id=f.id)
            created.append(ta.id)
        await s.commit()
    return created

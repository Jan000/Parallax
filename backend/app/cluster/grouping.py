"""Themen-Gruppierung für die Startseite.

Ein LLM (Standard: Haiku) ordnet neue Storys bestehenden oder neuen übergeordneten Themen zu und markiert
Dubletten. Das lokale Embedding allein trennt „dasselbe Ereignis“ nicht zuverlässig von „ähnlichem Thema“
(gemessen 12/2026: AUC 0,80) – innerhalb eines Themas ist eine lockerere Zusammenführung aber sicher, weil
fremde Ereignisse mit zufällig ähnlichen Vektoren dort nicht landen.

Inkrementell: Jeder Lauf schickt nur noch nicht eingeordnete Storys plus eine kompakte Liste der offenen Themen.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.db.models import LlmSettings, LlmUsage, Story, StoryGroup
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

PURPOSE = "story_grouping"
CATEGORIES = ["Politik Deutschland", "International", "Wirtschaft", "Gesellschaft", "Wissenschaft & Technik", "Kultur & Medien", "Sport", "Panorama"]
STORY_WINDOW_H = 48  # nur Storys mit Aktivität in diesem Zeitraum werden eingeordnet
GROUP_OPEN_H = 72  # Themen ohne neue Storys so lange offen, danach archiviert
MAX_OPEN_GROUPS = 90  # so viele offene Themen bekommt das Modell zur Auswahl
DUP_SLACK = 0.03  # vom Modell als Dublette markierte Paare dürfen so viel unter der Schwelle liegen


class NewGroup(BaseModel):
    key: str = Field(description="Platzhalter für ein neues Thema: N1, N2, …")
    label: str = Field(description="Kurzer, neutraler Themenname, 1–5 Wörter, z. B. „Landtagswahl Sachsen-Anhalt“")
    category: str = Field(description="Ressort, genau eines aus der Liste")


class Assignment(BaseModel):
    story: int = Field(description="Story-ID")
    group: str = Field(description="G<ID> eines bestehenden Themas oder Platzhalter N<k> eines neuen Themas")


class Duplicate(BaseModel):
    story_ids: list[int] = Field(description="Story-IDs, die exakt dasselbe Ereignis beschreiben")


class GroupingOut(BaseModel):
    new_groups: list[NewGroup]
    assignments: list[Assignment]
    duplicates: list[Duplicate]


SYSTEM_PROMPT = f"""Du ordnest Nachrichten-Storys übergeordneten Themen zu, damit eine Startseite verwandte Meldungen bündeln kann.

- Ein Thema bündelt Storys zum selben konkreten Geschehen oder Handlungsstrang (z. B. „Landtagswahl Sachsen-Anhalt“, „Ukraine-Krieg“, „Wetten, dass..? mit den Kaulitz-Brüdern“, „Bundesliga, 14. Spieltag“).
- KEINE Sammelthemen nach Ressort oder Art („Unfälle“, „Gesundheit“, „Trump-Regierung“, „Panorama“): Verschiedene Unfälle, Studien oder Einzelentscheidungen sind verschiedene Themen. Eine Story ohne passenden Partner bekommt ein eigenes Thema.
- Ordne eine Story einem bestehenden Thema (G…) zu, wenn sie dazugehört; sonst lege ein neues an (N1, N2, …) mit kurzem, neutralem Namen und Ressort aus: {", ".join(CATEGORIES)}.
- Dubletten: Gruppen von Storys, die exakt dasselbe Ereignis beschreiben (gleiche Meldung aus verschiedenen Quellen, etwa „Ralph Siegel gestorben“ zweimal). Andere Aspekte desselben Themas sind KEINE Dubletten.
- Jede neue Story genau einmal zuordnen. Namen auf Deutsch."""


def _usage_today_q(day0: datetime):
    return select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0)


async def spent_today(s) -> Decimal:
    from app.llm.budget import period_starts

    day0, _ = period_starts()
    return Decimal(str(await s.scalar(_usage_today_q(day0)) or 0))


async def _open_groups(s) -> list[tuple[StoryGroup, list[str]]]:
    since = datetime.now(UTC) - timedelta(hours=GROUP_OPEN_H)
    groups = (
        await s.scalars(
            select(StoryGroup).where(StoryGroup.status == "active", StoryGroup.last_updated >= since).order_by(StoryGroup.relevance.desc()).limit(MAX_OPEN_GROUPS)
        )
    ).all()
    out = []
    for g in groups:
        titles = (
            await s.scalars(select(Story.title).where(Story.group_id == g.id, Story.status == "active").order_by(Story.relevance_score.desc()).limit(3))
        ).all()
        out.append((g, [t for t in titles if t]))
    return out


def build_prompt(groups: list[tuple[StoryGroup, list[str]]], stories: list[Story]) -> str:
    parts = []
    if groups:
        parts.append("BESTEHENDE THEMEN:")
        for g, titles in groups:
            parts.append(f"[G{g.id}] {g.label} ({g.category}): " + " | ".join(t[:90] for t in titles))
    else:
        parts.append("BESTEHENDE THEMEN: keine")
    parts.append("\nNEUE STORYS (ID, Quellenzahl, Titel | wichtige Namen):")
    for st in stories:
        parts.append(f"[{st.id}] ({st.source_count} Quellen) {st.title or ''} | {', '.join((st.top_entities or [])[:4])}")
    return "\n".join(parts)


async def _links(s, ids: list[int]) -> dict[tuple[int, int], float]:
    """Average-Linkage aller Story-Paare innerhalb eines Themas (mittlere Ähnlichkeit aller Artikelpaare)."""
    if len(ids) < 2:
        return {}
    rows = (
        await s.execute(
            text(
                """SELECT x.story_id AS a, y.story_id AS b, avg(1 - (x.embedding <=> y.embedding)) AS link
                   FROM articles x JOIN articles y ON x.story_id < y.story_id
                   WHERE x.story_id = ANY(:ids) AND y.story_id = ANY(:ids)
                   GROUP BY x.story_id, y.story_id"""
            ),
            {"ids": ids},
        )
    ).all()
    return {(r.a, r.b): float(r.link) for r in rows}


async def merge_in_groups(s, group_ids: set[int], threshold: float, llm_dups: set[frozenset[int]]) -> int:
    """Dubletten innerhalb eines Themas zusammenführen (größere Story bleibt)."""
    from app.cluster.clusterer import merge_into, refresh_story

    merged = 0
    touched: set[int] = set()
    for gid in group_ids:
        members = {st.id: st for st in (await s.scalars(select(Story).where(Story.group_id == gid, Story.status == "active"))).all()}
        links = await _links(s, list(members))
        alias: dict[int, int] = {}

        def root(i: int) -> int:
            while i in alias:
                i = alias[i]
            return i

        for (a, b), link in sorted(links.items(), key=lambda kv: -kv[1]):
            ok = link >= threshold or (frozenset((a, b)) in llm_dups and link >= threshold - DUP_SLACK)
            if not ok:
                continue
            ra, rb = root(a), root(b)
            if ra == rb:
                continue
            keep, drop = (ra, rb) if members[ra].article_count >= members[rb].article_count else (rb, ra)
            await merge_into(s, keep, drop)
            members[keep].article_count += members[drop].article_count
            alias[drop] = keep
            touched.add(keep)
            merged += 1
    for sid in touched:
        await refresh_story(s, sid)
    if touched:
        await s.flush()
    return merged


REFRESH_SQL = """
UPDATE story_groups g SET
  story_count = x.n, source_count = x.src, relevance = x.rel, last_updated = x.lu
FROM (
  SELECT st.group_id AS gid, count(DISTINCT st.id) AS n,
         (SELECT count(DISTINCT a.source_id) FROM articles a JOIN stories s2 ON s2.id = a.story_id
           WHERE s2.group_id = st.group_id AND s2.status = 'active') AS src,
         coalesce(max(st.relevance_score), 0) + 0.15 * coalesce(sum(st.relevance_score), 0) AS rel,
         max(st.last_updated) AS lu
  FROM stories st WHERE st.status = 'active' AND st.group_id IS NOT NULL
    AND (CAST(:ids AS bigint[]) IS NULL OR st.group_id = ANY(CAST(:ids AS bigint[])))
  GROUP BY st.group_id
) x WHERE g.id = x.gid
"""


async def refresh_groups(s, ids: list[int] | None = None) -> None:
    """Kennzahlen der Themen neu berechnen; leere/alte Themen archivieren."""
    await s.execute(text(REFRESH_SQL), {"ids": ids})
    await s.execute(
        text(
            """UPDATE story_groups g SET status = 'archived'
               WHERE g.status = 'active' AND (g.last_updated < now() - make_interval(hours => :h)
                 OR NOT EXISTS (SELECT 1 FROM stories st WHERE st.group_id = g.id AND st.status = 'active'))"""
        ),
        {"h": GROUP_OPEN_H},
    )


async def refresh_all_groups() -> None:
    async with SessionLocal() as s:
        await refresh_groups(s)
        await s.commit()


def _norm_category(c: str) -> str:
    c = (c or "").strip()
    for cat in CATEGORIES:
        if c.lower() == cat.lower():
            return cat
    for cat in CATEGORIES:
        if c and (c.lower() in cat.lower() or cat.lower().split()[0] in c.lower()):
            return cat
    return "Panorama"


_lock = asyncio.Lock()  # automatischer und manueller Lauf laufen im selben Worker-Prozess


async def run_grouping(force: bool = False) -> dict:
    """Wird alle 10 Min. vom Worker aufgerufen (läuft nur zu den eingestellten Takten) oder manuell mit force=True."""
    if _lock.locked():
        return {"skipped": "läuft bereits"}
    async with _lock:
        return await _run_grouping(force)


async def _run_grouping(force: bool) -> dict:
    from app.llm import schedule
    from app.llm.budget import TZ
    from app.llm.client import api_key_configured, structured_call
    from app.llm.quote import expected_output

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if cfg is None:
            return {"skipped": "keine Einstellungen"}
        now_local = datetime.now(UTC).astimezone(TZ)
        last = cfg.grouping_last_run_at.astimezone(TZ) if cfg.grouping_last_run_at else None

        async def done(status: str, **extra) -> dict:
            cfg.grouping_last_run_at = datetime.now(UTC)
            cfg.grouping_last_status = status
            await s.commit()
            return {"status": status, **extra}

        if not force:
            if not cfg.grouping_enabled or not cfg.enabled:
                return {"skipped": "Gruppierung aus"}
            if schedule.due_slot(now_local, cfg.grouping_from_hour, cfg.grouping_to_hour, cfg.grouping_interval_min, last) is None:
                return {"skipped": "nicht fällig"}
        if not api_key_configured():
            return await done("Kein API-Key auf dem Server")
        spent = await spent_today(s)
        if spent >= cfg.grouping_daily_budget_eur:
            return await done(f"Tagesbudget erreicht ({spent:.3f} € von {cfg.grouping_daily_budget_eur:.2f} €)")

        since = datetime.now(UTC) - timedelta(hours=STORY_WINDOW_H)
        stories = (
            await s.scalars(
                select(Story)
                .where(Story.status == "active", Story.group_id.is_(None), Story.source_count >= cfg.grouping_min_sources, Story.last_updated >= since)
                .order_by(Story.relevance_score.desc())
                .limit(cfg.grouping_max_stories)
            )
        ).all()
        if not stories:
            await refresh_groups(s)
            return await done("Keine neuen Storys – nichts zu tun")
        groups = await _open_groups(s)
        user = build_prompt(groups, list(stories))
        exp_out, _ = await expected_output(s, PURPOSE, cfg.grouping_model, None, 25 * len(stories) + 300)
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=GroupingOut, purpose=PURPOSE, model=cfg.grouping_model,
            max_tokens=min(32000, 120 * len(stories) + 8000), effort="low", expected_output_tokens=exp_out,
            budget_mode="ignore",  # eigenes Tagesbudget (oben geprüft) statt des allgemeinen; Guthaben wird weiterhin geprüft
        )
        if res.status != "ok" or not res.parsed:
            return await done(f"Fehler: {res.status} {res.detail or ''}".strip())
        out: GroupingOut = res.parsed

        by_id = {st.id: st for st in stories}
        existing = {f"G{g.id}": g for g, _ in groups}
        created: dict[str, StoryGroup] = {}
        for ng in out.new_groups:
            key = ng.key.strip().upper()
            if key in created or not ng.label.strip():
                continue
            g = StoryGroup(label=ng.label.strip()[:96], category=_norm_category(ng.category), status="active")
            s.add(g)
            created[key] = g
        await s.flush()
        touched: set[int] = set()
        assigned = 0
        for a in out.assignments:
            st = by_id.get(a.story)
            key = re.sub(r"\s", "", a.group).upper()
            g = existing.get(key) or created.get(key)
            if st is None or g is None or st.group_id is not None:
                continue
            st.group_id = g.id
            touched.add(g.id)
            assigned += 1
        # vom Modell vergessene Storys bekommen ein eigenes Thema (sonst würden sie bei jedem Lauf erneut geschickt)
        for st in stories:
            if st.group_id is None:
                g = StoryGroup(label=(st.title or "Meldung")[:96], category="Panorama", status="active")
                s.add(g)
                await s.flush()
                st.group_id = g.id
                touched.add(g.id)
        await s.flush()

        merged = 0
        if cfg.grouping_merge:
            dups = {frozenset((a, b)) for d in out.duplicates for a in d.story_ids for b in d.story_ids if a != b}
            merged = await merge_in_groups(s, touched, cfg.grouping_merge_threshold, dups)
        await refresh_groups(s)
        status = (f"{len(stories)} Storys eingeordnet ({assigned} vom Modell), {len(created)} neue Themen, {merged} Dubletten zusammengeführt · "
                  f"{float(res.cost_eur or 0):.4f} €")
        result = await done(status, stories=len(stories), new_groups=len(created), merged=merged)
    if merged:
        from app.scoring.scorer import score_stories

        async with SessionLocal() as s2:
            ids = [r for r in (await s2.scalars(select(Story.id).where(Story.group_id.in_(touched), Story.status == "active"))).all()]
        await score_stories(set(ids))
    log.info("grouping: %s", status)
    return result


async def grouping_status(s, cfg: LlmSettings) -> dict:
    from app.llm import schedule
    from app.llm.budget import TZ

    now = datetime.now(UTC).astimezone(TZ)
    last = cfg.grouping_last_run_at.astimezone(TZ) if cfg.grouping_last_run_at else None
    costs = [float(c) for c in (
        await s.scalars(select(LlmUsage.cost_eur).where(LlmUsage.purpose == PURPOSE, LlmUsage.status == "ok").order_by(LlmUsage.id.desc()).limit(10))
    ).all() if c is not None]
    per_run = sorted(costs)[len(costs) // 2] if costs else None
    runs_day = len(schedule._slots(now, cfg.grouping_from_hour, cfg.grouping_to_hour, cfg.grouping_interval_min))
    since = datetime.now(UTC) - timedelta(hours=STORY_WINDOW_H)
    pending = await s.scalar(
        select(func.count()).select_from(Story).where(
            Story.status == "active", Story.group_id.is_(None), Story.source_count >= cfg.grouping_min_sources, Story.last_updated >= since
        )
    ) or 0
    groups = await s.scalar(select(func.count()).select_from(StoryGroup).where(StoryGroup.status == "active")) or 0
    active = cfg.grouping_enabled and cfg.enabled
    # pro Tag gedeckelt durch das eigene Tagesbudget
    per_day = min(per_run * runs_day, float(cfg.grouping_daily_budget_eur)) if per_run is not None else None
    return {
        "last_run_at": cfg.grouping_last_run_at,
        "last_status": cfg.grouping_last_status,
        "next_run_at": schedule.next_run(now, cfg.grouping_from_hour, cfg.grouping_to_hour, cfg.grouping_interval_min, last) if active else None,
        "spent_today_eur": float(await spent_today(s)),
        "cost_per_run_eur": per_run,
        "runs_per_day": runs_day,
        "projected_month_eur": round(per_day * 30, 2) if per_day is not None else None,
        "pending_stories": pending,
        "active_groups": groups,
    }

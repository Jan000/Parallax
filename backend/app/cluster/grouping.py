"""Themen-Einordnung für die Startseite: Ressort → Dachthema → Story.

- Dachthema: langlebiger Schauplatz/Handlungsstrang („Fußball-Bundesliga“, „Ukraine-Krieg“), bleibt über Tage/Wochen
  dieselbe ID; entsteht erst ab zwei Storys, wird nach DACH_OPEN_H ohne neue Storys archiviert.
- Einzelmeldung: Story ohne passendes Dachthema, nur einem Ressort zugeordnet; kann später mit einer neuen Story
  zusammen ein Dachthema bilden (die jüngsten Einzelmeldungen werden dem Modell dafür mitgeschickt).
- Dubletten: das lokale Embedding allein trennt „dasselbe Ereignis“ nicht zuverlässig von „ähnlichem Thema“
  (gemessen 12/2026: AUC 0,80). Zusammengeführt wird daher nur innerhalb eines Dachthemas (Schwelle) oder bei
  vom Modell markierten Dubletten (etwas lockerere Schwelle).

Inkrementell: Jeder Lauf schickt nur noch nicht eingeordnete Storys plus kompakte Listen der Dachthemen/Einzelmeldungen.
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
DACH_OPEN_H = 168  # Dachthemen ohne neue Storys so lange offen, danach archiviert
SINGLES_H = 24  # Einzelmeldungen dieses Zeitraums kann das Modell in neue Dachthemen ziehen
MAX_SINGLES = 60
DUP_SLACK = 0.03  # vom Modell als Dublette markierte Paare dürfen so viel unter der Schwelle liegen


class NewTopic(BaseModel):
    key: str = Field(description="Platzhalter für ein neues Dachthema: N1, N2, …")
    label: str = Field(description="Kurzer, neutraler Name des Dachthemas, 1–4 Wörter, z. B. „Fußball-Bundesliga“")
    category: str = Field(description="Ressort, genau eines aus der Liste")


class Assignment(BaseModel):
    story: int = Field(description="Story-ID")
    target: str = Field(description="G<ID> (bestehendes Dachthema), N<k> (neues Dachthema) oder E (Einzelmeldung)")
    category: str = Field(description="Ressort der Story, genau eines aus der Liste")


class Duplicate(BaseModel):
    story_ids: list[int] = Field(description="Story-IDs, die exakt dasselbe Ereignis beschreiben")


class GroupingOut(BaseModel):
    new_topics: list[NewTopic]
    assignments: list[Assignment]
    duplicates: list[Duplicate]


SYSTEM_PROMPT = f"""Du ordnest Nachrichten-Storys für eine Startseite ein: Ressort → Dachthema → Story.

Dachthema = Schauplatz oder Handlungsstrang, der über Tage oder Wochen trägt und viele verschiedene Ereignisse umfasst, z. B. „Fußball-Bundesliga“, „Ski-Weltcup“, „Ukraine-Krieg“, „Nahost-Konflikt“, „Iran-Krieg“, „US-Politik unter Trump“, „Landtagswahl Sachsen-Anhalt“, „Rentenreform“, „Deutsche Autoindustrie“.
- NICHT nach Art der Meldung bündeln: „Unfälle“, „Kriminalität“, „Gesundheit“, „Wetter“, „Todesfälle“ sind keine Dachthemen.
- Bestehende Dachthemen (G…) klar bevorzugen; Namen bleiben, wie sie sind.
- Ein neues Dachthema (N1, N2, …) nur, wenn mindestens ZWEI Storys dazugehören – neue Storys oder bisherige Einzelmeldungen (die du dafür ebenfalls zuordnen darfst).
- Höchstens etwa 10 Dachthemen je Ressort. Eine Story ohne passendes Dachthema ist eine Einzelmeldung (Ziel „E“).
- Jede neue Story genau einmal zuordnen und ihr Ressort angeben ({", ".join(CATEGORIES)}). Bisherige Einzelmeldungen nur nennen, wenn sie in ein Dachthema wechseln.
- Dubletten: Gruppen von Storys (auch über die Listen hinweg), die exakt dasselbe Ereignis beschreiben. Andere Aspekte desselben Themas sind KEINE Dubletten.
- Namen auf Deutsch."""


async def spent_today(s) -> Decimal:
    from app.llm.budget import period_starts

    day0, _ = period_starts()
    v = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0))
    return Decimal(str(v or 0))


async def _open_topics(s) -> list[tuple[StoryGroup, list[str]]]:
    since = datetime.now(UTC) - timedelta(hours=DACH_OPEN_H)
    groups = (
        await s.scalars(select(StoryGroup).where(StoryGroup.status == "active", StoryGroup.last_updated >= since).order_by(StoryGroup.category, StoryGroup.relevance.desc()))
    ).all()
    out = []
    for g in groups:
        titles = (
            await s.scalars(select(Story.title).where(Story.group_id == g.id, Story.status == "active").order_by(Story.last_updated.desc()).limit(2))
        ).all()
        out.append((g, [t for t in titles if t]))
    return out


async def _recent_singles(s, exclude: set[int]) -> list[Story]:
    since = datetime.now(UTC) - timedelta(hours=SINGLES_H)
    rows = (
        await s.scalars(
            select(Story).where(Story.status == "active", Story.group_id.is_(None), Story.category.is_not(None), Story.last_updated >= since)
            .order_by(Story.relevance_score.desc()).limit(MAX_SINGLES)
        )
    ).all()
    return [r for r in rows if r.id not in exclude]


def _line(st: Story) -> str:
    return f"[{st.id}] ({st.source_count} Quellen) {st.title or ''} | {', '.join((st.top_entities or [])[:4])}"


def build_prompt(topics: list[tuple[StoryGroup, list[str]]], singles: list[Story], stories: list[Story]) -> str:
    parts = ["BESTEHENDE DACHTHEMEN:" if topics else "BESTEHENDE DACHTHEMEN: keine"]
    for g, titles in topics:
        parts.append(f"[G{g.id}] {g.label} ({g.category}): " + " | ".join(t[:80] for t in titles))
    if singles:
        parts.append("\nBISHERIGE EINZELMELDUNGEN (nur zuordnen, wenn sie in ein Dachthema wechseln):")
        parts += [f"{_line(st)} | {st.category}" for st in singles]
    parts.append("\nNEUE STORYS:")
    parts += [_line(st) for st in stories]
    return "\n".join(parts)


def _norm_category(c: str) -> str:
    c = (c or "").strip()
    for cat in CATEGORIES:
        if c.lower() == cat.lower():
            return cat
    for cat in CATEGORIES:
        if c and (c.lower() in cat.lower() or cat.lower().split()[0] in c.lower()):
            return cat
    return "Panorama"


def plan_assignments(out: GroupingOut, new_ids: set[int], single_ids: set[int], existing: set[str]) -> tuple[dict[int, tuple[str, str]], dict[str, NewTopic]]:
    """LLM-Ausgabe → {story_id: (ziel, ressort)} mit ziel = G<id> | N<k> | E. Neue Dachthemen mit weniger als zwei
    Storys werden aufgelöst (Storys → Einzelmeldung). Nicht genannte neue Storys werden Einzelmeldungen."""
    topics = {t.key.strip().upper(): t for t in out.new_topics if t.label.strip()}
    plan: dict[int, tuple[str, str]] = {}
    for a in out.assignments:
        if a.story not in new_ids and a.story not in single_ids:
            continue
        tgt = re.sub(r"\s", "", a.target).upper()
        if tgt.startswith("G"):
            tgt = tgt if tgt in existing else "E"
        elif tgt.startswith("N"):
            tgt = tgt if tgt in topics else "E"
        else:
            tgt = "E"
        if a.story in single_ids and tgt == "E":
            continue  # bleibt einfach Einzelmeldung
        plan.setdefault(a.story, (tgt, _norm_category(a.category)))
    counts: dict[str, int] = {}
    for tgt, _ in plan.values():
        counts[tgt] = counts.get(tgt, 0) + 1
    for sid, (tgt, cat) in list(plan.items()):
        if tgt.startswith("N") and counts.get(tgt, 0) < 2:
            if sid in single_ids:
                del plan[sid]
            else:
                plan[sid] = ("E", cat)
    for sid in new_ids:
        plan.setdefault(sid, ("E", "Panorama"))
    used = {tgt for tgt, _ in plan.values()}
    return plan, {k: t for k, t in topics.items() if k in used}


async def _pair_link(s, a: int, b: int) -> float:
    v = await s.scalar(
        text("SELECT avg(1 - (x.embedding <=> y.embedding)) FROM articles x, articles y WHERE x.story_id = :a AND y.story_id = :b"), {"a": a, "b": b}
    )
    return float(v or 0)


async def _merge_pairs(s, pairs: list[tuple[float, int, int]]) -> int:
    """Paare (Linkage, a, b) absteigend zusammenführen; größere Story bleibt."""
    from app.cluster.clusterer import merge_into, refresh_story

    if not pairs:
        return 0
    alias: dict[int, int] = {}

    def root(i: int) -> int:
        while i in alias:
            i = alias[i]
        return i

    ids = {x for _, a, b in pairs for x in (a, b)}
    size = dict((await s.execute(select(Story.id, Story.article_count).where(Story.id.in_(ids)))).all())
    merged, touched = 0, set()
    for _, a, b in sorted(pairs, reverse=True):
        ra, rb = root(a), root(b)
        if ra == rb:
            continue
        keep, drop = (ra, rb) if size.get(ra, 0) >= size.get(rb, 0) else (rb, ra)
        await merge_into(s, keep, drop)
        size[keep] = size.get(keep, 0) + size.get(drop, 0)
        alias[drop] = keep
        touched.add(keep)
        merged += 1
    for sid in touched:
        await refresh_story(s, sid)
    await s.flush()
    return merged


async def find_merges(s, group_ids: set[int], threshold: float, llm_dups: set[frozenset[int]]) -> list[tuple[float, int, int]]:
    """Kandidaten: alle Paare innerhalb der Dachthemen über der Schwelle + vom Modell markierte Dubletten knapp darunter;
    beide nur, wenn die Storys höchstens FOLLOWUP_H nacheinander begonnen haben."""
    from app.cluster.clusterer import FOLLOWUP_H

    pairs: dict[frozenset[int], tuple[float, int, int]] = {}
    if group_ids:
        rows = (
            await s.execute(
                text(
                    """SELECT x.story_id AS a, y.story_id AS b, avg(1 - (x.embedding <=> y.embedding)) AS link
                       FROM articles x JOIN articles y ON x.story_id < y.story_id
                       JOIN stories sx ON sx.id = x.story_id JOIN stories sy ON sy.id = y.story_id
                       WHERE sx.group_id = ANY(:g) AND sy.group_id = sx.group_id AND sx.status = 'active' AND sy.status = 'active'
                         AND abs(extract(epoch FROM sx.first_seen - sy.first_seen)) / 3600 <= :gap
                       GROUP BY x.story_id, y.story_id"""
                ),
                {"g": list(group_ids), "gap": FOLLOWUP_H},
            )
        ).all()
        for r in rows:
            if float(r.link) >= threshold:
                pairs[frozenset((r.a, r.b))] = (float(r.link), r.a, r.b)
    for d in llm_dups:
        if d in pairs or len(d) != 2:
            continue
        a, b = sorted(d)
        fa = await s.scalar(select(Story.first_seen).where(Story.id == a))
        fb = await s.scalar(select(Story.first_seen).where(Story.id == b))
        if fa and fb and abs((fa - fb).total_seconds()) / 3600 > FOLLOWUP_H:
            continue  # Folgeereignis, keine Dublette (Story = ein Ereignis, siehe clusterer)
        link = await _pair_link(s, a, b)
        if link >= threshold - DUP_SLACK:
            pairs[d] = (link, a, b)
    return list(pairs.values())


REFRESH_SQL = """
UPDATE story_groups g SET
  story_count = x.n, source_count = x.src, relevance = x.rel, last_updated = x.lu
FROM (
  SELECT st.group_id AS gid, count(DISTINCT st.id) AS n,
         (SELECT count(DISTINCT a.source_id) FROM articles a JOIN stories s2 ON s2.id = a.story_id
           WHERE s2.group_id = st.group_id AND s2.status = 'active' AND s2.last_updated >= now() - interval '24 hours') AS src,
         -- aktuelle Bedeutung: nur Storys der letzten 24 h zählen
         coalesce(max(st.relevance_score) FILTER (WHERE st.last_updated >= now() - interval '24 hours'), 0)
           + 0.15 * coalesce(sum(st.relevance_score) FILTER (WHERE st.last_updated >= now() - interval '24 hours'), 0) AS rel,
         max(st.last_updated) AS lu
  FROM stories st WHERE st.status = 'active' AND st.group_id IS NOT NULL
    AND (CAST(:ids AS bigint[]) IS NULL OR st.group_id = ANY(CAST(:ids AS bigint[])))
  GROUP BY st.group_id
) x WHERE g.id = x.gid
"""


async def refresh_groups(s, ids: list[int] | None = None) -> None:
    """Kennzahlen der Dachthemen neu berechnen; leere/alte archivieren."""
    await s.execute(text(REFRESH_SQL), {"ids": ids})
    await s.execute(
        text(
            """UPDATE story_groups g SET status = 'archived'
               WHERE g.status = 'active' AND (g.last_updated < now() - make_interval(hours => :h)
                 OR NOT EXISTS (SELECT 1 FROM stories st WHERE st.group_id = g.id AND st.status = 'active'))"""
        ),
        {"h": DACH_OPEN_H},
    )


async def refresh_all_groups() -> None:
    async with SessionLocal() as s:
        await refresh_groups(s)
        await s.commit()


_lock = asyncio.Lock()  # automatischer und manueller Lauf laufen im selben Worker-Prozess


async def run_grouping(force: bool = False, override_budget: bool = False) -> dict:
    """Wird alle 10 Min. vom Worker aufgerufen (läuft nur zu den eingestellten Takten) oder manuell mit force=True."""
    if _lock.locked():
        return {"skipped": "läuft bereits"}
    async with _lock:
        return await _run_grouping(force, override_budget)


async def _run_grouping(force: bool, override_budget: bool = False) -> dict:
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
        if spent >= cfg.grouping_daily_budget_eur and not override_budget:
            return await done(f"Tagesbudget erreicht ({spent:.3f} € von {cfg.grouping_daily_budget_eur:.2f} €)")

        since = datetime.now(UTC) - timedelta(hours=STORY_WINDOW_H)
        stories = (
            await s.scalars(
                select(Story)
                .where(Story.status == "active", Story.category.is_(None), Story.group_id.is_(None),
                       Story.source_count >= cfg.grouping_min_sources, Story.last_updated >= since)
                .order_by(Story.relevance_score.desc())
                .limit(cfg.grouping_max_stories)
            )
        ).all()
        if not stories:
            await refresh_groups(s)
            return await done("Keine neuen Storys – nichts zu tun")
        topics = await _open_topics(s)
        new_ids = {st.id for st in stories}
        singles = await _recent_singles(s, new_ids)
        user = build_prompt(topics, singles, list(stories))
        exp_out, _ = await expected_output(s, PURPOSE, cfg.grouping_model, None, 30 * len(stories) + 400)
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=GroupingOut, purpose=PURPOSE, model=cfg.grouping_model,
            max_tokens=min(32000, 120 * len(stories) + 8000), effort="low", expected_output_tokens=exp_out,
            budget_mode="ignore",  # eigenes Tagesbudget (oben geprüft) statt des allgemeinen; Guthaben wird weiterhin geprüft
        )
        if res.status != "ok" or not res.parsed:
            return await done(f"Fehler: {res.status} {res.detail or ''}".strip())
        out: GroupingOut = res.parsed

        existing = {f"G{g.id}": g for g, _ in topics}
        by_id = {st.id: st for st in list(stories) + singles}
        plan, new_topics = plan_assignments(out, new_ids, {st.id for st in singles}, set(existing))
        created: dict[str, StoryGroup] = {}
        for key, t in new_topics.items():
            g = StoryGroup(label=t.label.strip()[:96], category=_norm_category(t.category), status="active")
            s.add(g)
            created[key] = g
        await s.flush()
        touched: set[int] = set()
        moved = 0
        for sid, (tgt, cat) in plan.items():
            st = by_id[sid]
            g = existing.get(tgt) or created.get(tgt)
            if g is not None:
                if sid not in new_ids:
                    moved += 1
                st.group_id = g.id
                st.category = g.category
                touched.add(g.id)
            else:
                st.category = cat
        await s.flush()

        merged = 0
        if cfg.grouping_merge:
            dups = {frozenset((a, b)) for d in out.duplicates for a in d.story_ids for b in d.story_ids if a < b and a in by_id and b in by_id}
            merged = await _merge_pairs(s, await find_merges(s, touched, cfg.grouping_merge_threshold, dups))
        await refresh_groups(s)
        in_topics = sum(1 for sid in new_ids if plan[sid][0] != "E")
        status = (f"{len(stories)} Storys eingeordnet ({in_topics} in Dachthemen, {len(stories) - in_topics} Einzelmeldungen), "
                  f"{len(created)} neue Dachthemen, {moved} Einzelmeldungen umgezogen, {merged} Dubletten zusammengeführt · "
                  f"{float(res.cost_eur or 0):.4f} €")
        result = await done(status, stories=len(stories), new_topics=len(created), merged=merged)
    if merged:
        from app.scoring.scorer import score_stories

        async with SessionLocal() as s2:
            ids = (await s2.scalars(select(Story.id).where(Story.group_id.in_(touched or {0}), Story.status == "active"))).all()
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
            Story.status == "active", Story.category.is_(None), Story.group_id.is_(None),
            Story.source_count >= cfg.grouping_min_sources, Story.last_updated >= since,
        )
    ) or 0
    groups = await s.scalar(select(func.count()).select_from(StoryGroup).where(StoryGroup.status == "active")) or 0
    active = cfg.grouping_enabled and cfg.enabled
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

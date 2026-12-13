"""Option „KI-Feinzuordnung“: kleine, neue Storys gegen nahe Kandidaten-Storys vom Modell prüfen lassen.

Die lokale Zuordnung (clusterer.choose_story) ist bewusst streng (≥ 2 Nachbarn mit Ähnlichkeit ≥ 0,92) und lässt
dadurch Meldungen zum selben Ereignis teils als Einzel-Storys stehen (Auswertung 12/2026: ~⅓ der gleichen Paare
getrennt). Hier entscheidet ein Modell nur die Grauzone: Storys mit ≤ SMALL_MAX Artikeln, jünger als LOOKBACK_H, die
einer anderen Story nahekommen (Ähnlichkeit ≥ CAND_SIM, Beginn ≤ FOLLOWUP_H auseinander). Antwort je Story:
Kandidat 1–3 oder 0 („im Zweifel 0“). Treffer werden in den Kandidaten zusammengeführt.

Eigenes Tagesbudget (llm_settings.cluster_judge_daily_budget_eur, Zweck „cluster_judge“, zählt nicht gegen das
allgemeine Budget). Geprüfte Storys erhalten stories.judged_at und werden nicht erneut geschickt.
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.cluster.clusterer import FOLLOWUP_H, LOCK_ID, merge_into, refresh_story
from app.db.models import LlmSettings, LlmUsage, Story
from app.db.session import SessionLocal
from app.llm.budget import TZ, period_starts
from app.llm.client import structured_call

log = logging.getLogger(__name__)

PURPOSE = "cluster_judge"
SMALL_MAX, LOOKBACK_H, MIN_AGE_MIN = 3, 24, 10
CAND_SIM, MAX_CANDS = 0.88, 3  # unter 0,88 lagen 27 % der Fälle, aber nur 4 % der echten Zuordnungen (Auswertung 12/2026)
BATCH, PER_RUN = 8, 80
RUNS_PER_DAY = 144  # Job alle 10 Minuten; je Lauf höchstens 2/RUNS_PER_DAY des Tagesbudgets → über den Tag verteilt

SYSTEM = """Du ordnest für einen neutralen Nachrichten-Aggregator Meldungen „Storys“ zu.
Eine Story ist ein konkretes Ereignis bzw. eine konkrete Nachricht samt unmittelbarer Reaktionen, Hintergründe und
Live-Berichte genau dazu – auch in anderer Sprache oder aus anderer Perspektive.
NICHT dieselbe Story sind: eigenständige frühere/spätere Ereignisse desselben Vorgangs (nächster Spieltag, Urteil nach
Anklage, neue Abstimmung), und Meldungen, die nur Thema, Ort, Person oder Rubrik teilen (zwei verschiedene Unfälle,
Wetter in zwei Regionen, zwei Gesetze).
Für jede neue Meldung: Nenne die Nummer der Kandidaten-Story, zu der sie gehört, oder 0. Im Zweifel 0.
Gib zusätzlich an, ob du dir sicher bist (sicher=true nur, wenn Titel/Texte eindeutig dasselbe konkrete Ereignis beschreiben)."""


class Decision(BaseModel):
    n: int  # Nummer der neuen Meldung
    story: int  # 1..3 = Kandidat, 0 = keiner
    sicher: bool  # nur sichere Zuordnungen werden ausgeführt (Präzision 79 % statt 71 %, gemessen an Sonnet)


class JudgeOut(BaseModel):
    items: list[Decision]


CAND_SQL = """
WITH mine AS (
  SELECT a.embedding, coalesce(a.published_at, a.fetched_at) AS ts FROM articles a WHERE a.story_id = :sid AND a.state = 'clustered'
)
SELECT nb.story_id, max(nb.sim) AS sim
FROM mine m
JOIN LATERAL (
  SELECT y.story_id, 1 - (y.embedding <=> m.embedding) AS sim FROM articles y
  WHERE y.story_id IS NOT NULL AND y.story_id <> :sid AND y.state = 'clustered'
    AND coalesce(y.published_at, y.fetched_at) BETWEEN m.ts - interval '36 hours' AND m.ts + interval '36 hours'
  ORDER BY y.embedding <=> m.embedding LIMIT 20
) nb ON true
JOIN stories st ON st.id = nb.story_id AND st.status = 'active'
  AND abs(extract(epoch FROM st.first_seen - :first)) / 3600 <= :gap
GROUP BY nb.story_id
HAVING max(nb.sim) >= :min
ORDER BY max(nb.sim) DESC
LIMIT :k
"""


async def spent_today(s) -> Decimal:
    day0, _ = period_starts()
    v = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0))
    return Decimal(str(v or 0))


async def _describe(s, story_id: int, n: int = 3, lead: int = 120) -> str:
    rows = (await s.execute(text(
        """SELECT DISTINCT ON (a.source_id) a.title, coalesce(a.lead, '') AS lead, coalesce(a.published_at, a.fetched_at) AS ts
           FROM articles a WHERE a.story_id = :s AND a.state = 'clustered' ORDER BY a.source_id, a.id"""), {"s": story_id})).all()
    rows = sorted(rows, key=lambda r: r.ts)[:n]
    return "\n".join(f"  - {r.ts.astimezone(TZ):%d.%m. %H:%M} | {r.title}" + (f" — {r.lead[:lead]}" if r.lead else "") for r in rows)


async def judge_pending(override_budget: bool = False, lookback_h: int = LOOKBACK_H, limit: int = PER_RUN, apply: bool = True) -> dict:
    """apply=False: nur entscheiden (Auswertung) – Ergebnis enthält dann „entscheidungen“ [(Story, Kandidaten, Wahl)],
    nichts wird zusammengeführt und judged_at nicht gesetzt."""
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not override_budget and await spent_today(s) >= cfg.cluster_judge_daily_budget_eur:
            return await _done(s, cfg, f"Tagesbudget erreicht ({float(cfg.cluster_judge_daily_budget_eur):.2f} €)")
        await s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        await s.execute(text("SET LOCAL hnsw.ef_search = 100"))
        small = (await s.scalars(select(Story).where(
            Story.status == "active", Story.judged_at.is_(None), Story.article_count <= SMALL_MAX,
            Story.first_seen >= now - timedelta(hours=lookback_h), Story.first_seen <= now - timedelta(minutes=MIN_AGE_MIN),
        ).order_by(Story.first_seen.desc()).limit(limit))).all()
        items: list[tuple[int, list[int], float]] = []
        for st in small:
            cands = (await s.execute(text(CAND_SQL), {"sid": st.id, "first": st.first_seen, "gap": FOLLOWUP_H, "min": CAND_SIM, "k": MAX_CANDS})).all()
            if cands:
                items.append((st.id, [c.story_id for c in cands], float(cands[0].sim)))
            elif apply and st.first_seen <= now - timedelta(hours=3):
                st.judged_at = now  # ohne Kandidaten (auch nach 3 h nicht): erledigt
        await s.commit()
    items.sort(key=lambda x: -x[2])  # aussichtsreichste zuerst
    run_cap = None if override_budget else float(cfg.cluster_judge_daily_budget_eur) * 2 / RUNS_PER_DAY
    stats = {"geprüft": 0, "mit_kandidaten": len(items), "zusammengeführt": 0, "kosten_eur": 0.0}
    decisions: list[tuple[int, list[int], int | None]] = []
    for b in range(0, len(items), BATCH):
        chunk = [(sid, cands) for sid, cands, _ in items[b:b + BATCH]]
        picks: list[tuple[int, int]] = []
        if run_cap is not None and stats["kosten_eur"] >= run_cap:
            break  # Rest beim nächsten Lauf (bleibt bis LOOKBACK_H im Rennen)
        async with SessionLocal() as s:
            cfg = await s.get(LlmSettings, 1)
            if not override_budget and await spent_today(s) >= cfg.cluster_judge_daily_budget_eur:
                break
            parts = []
            for k, (sid, cands) in enumerate(chunk, 1):
                block = [f"Neue Meldung {k}:\n{await _describe(s, sid)}"]
                for c, cid in enumerate(cands, 1):
                    block.append(f" Kandidat {k}.{c}:\n{await _describe(s, cid)}")
                parts.append("\n".join(block))
            user = ("Antworte für jede neue Meldung mit n = Nummer der Meldung und story = Nummer des Kandidaten (1–3) oder 0.\n\n"
                    + "\n\n".join(parts))
            res = await structured_call(s, cfg, system=SYSTEM, user=user, schema=JudgeOut, purpose=PURPOSE, model=cfg.cluster_judge_model,
                                        max_tokens=8000, effort="medium", expected_output_tokens=25 * len(chunk) + 300, budget_mode="ignore")
            if apply:
                await s.execute(text("UPDATE stories SET judged_at = :t WHERE id = ANY(:ids)"), {"t": now, "ids": [x[0] for x in chunk]})
            await s.commit()
            stats["geprüft"] += len(chunk)
            stats["kosten_eur"] += float(res.cost_eur or 0)
            if res.status != "ok" or not res.parsed:
                log.warning("cluster_judge: Aufruf fehlgeschlagen (%s)", res.status)
                continue
            picks = [(chunk[d.n - 1][0], chunk[d.n - 1][1][d.story - 1]) for d in res.parsed.items
                     if d.sicher and 1 <= d.n <= len(chunk) and 1 <= d.story <= len(chunk[d.n - 1][1])]
            chosen = dict(picks)
            decisions += [(sid, cands, chosen.get(sid)) for sid, cands in chunk]
        if not apply:
            continue
        if picks:
            stats["zusammengeführt"] += await _apply(picks)
    if not apply:
        return {**stats, "entscheidungen": decisions}
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        return await _done(s, cfg, f"{stats['geprüft']} geprüft, {stats['mit_kandidaten']} mit Kandidaten, "
                                   f"{stats['zusammengeführt']} zugeordnet · " + f"{stats['kosten_eur']:.4f} €".replace(".", ","), stats)


async def _apply(picks: list[tuple[int, int]]) -> int:
    """Kleine Story in die gewählte Kandidaten-Story aufgehen lassen (nur wenn beide noch aktiv sind)."""
    from app.scoring.scorer import score_stories

    done, touched = 0, set()
    async with SessionLocal() as s:
        await s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
        for small, target in picks:
            a, b = await s.get(Story, small), await s.get(Story, target)
            if not a or not b or a.status != "active" or b.status != "active" or small == target:
                continue
            await merge_into(s, target, small)
            touched.add(target)
            done += 1
        for t in touched:
            await refresh_story(s, t)
        await s.commit()
    if touched:
        await score_stories(touched)
    return done


async def _done(s, cfg: LlmSettings, status: str, stats: dict | None = None) -> dict:
    cfg.cluster_judge_last_run_at, cfg.cluster_judge_last_status = datetime.now(UTC), status
    await s.commit()
    return {"status": status, **(stats or {})}


async def judge_status(s, cfg: LlmSettings) -> dict:
    day0, _ = period_starts()
    week = datetime.now(UTC) - timedelta(days=7)
    spent_week = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= week))
    first_use = await s.scalar(select(func.min(LlmUsage.ts)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= week))
    days = max(1.0, (datetime.now(UTC) - first_use).total_seconds() / 86400) if first_use else None
    return {
        "last_run_at": cfg.cluster_judge_last_run_at,
        "last_status": cfg.cluster_judge_last_status,
        "spent_today_eur": float(await spent_today(s)),
        "checked_today": await s.scalar(select(func.count()).select_from(Story).where(Story.judged_at >= day0)) or 0,
        "merged_today": await s.scalar(select(func.count()).select_from(Story).where(
            Story.judged_at >= day0, Story.status == "merged")) or 0,
        "projected_month_eur": round(float(spent_week) / days * 30, 2) if days else None,
    }

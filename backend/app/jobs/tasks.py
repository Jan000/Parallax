"""Periodische Jobs. queueing_lock verhindert, dass derselbe Job sich überlappt."""

import logging

from app.jobs.app import app

log = logging.getLogger("parallax.jobs")


@app.periodic(cron="*/10 * * * *")
@app.task(queueing_lock="recover_stalled", pass_context=False)
async def recover_stalled(timestamp: int) -> None:
    """Jobs, deren Worker nicht mehr lebt (z. B. nach Neustart), als fehlgeschlagen abschließen. Sonst bleiben sie auf
    „doing“ stehen, und periodische Jobs mit gleichem queueing_lock können hängen bleiben."""
    from procrastinate.jobs import Status

    for job in await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=600):
        await app.job_manager.finish_job(job, status=Status.FAILED, delete_job=False)
        log.warning("hängenden Job beendet: %s[%s]", job.task_name, job.id)


@app.periodic(cron="*/2 * * * *")
@app.task(queueing_lock="fetch_feeds", pass_context=False)
async def fetch_feeds(timestamp: int) -> None:
    from app.ingest.feeds import fetch_due_sources

    log.info("fetch_feeds: %s", await fetch_due_sources())


@app.periodic(cron="* * * * *")
@app.task(queueing_lock="process_articles", pass_context=False)
async def process_articles(timestamp: int) -> None:
    from app.ingest.extract import extract_pending

    import time

    t0, total = time.monotonic(), 0
    while time.monotonic() - t0 < 50:
        n = await extract_pending()
        total += n
        if n == 0:
            break
    if total:
        log.info("extracted %d articles", total)


@app.periodic(cron="* * * * *")
@app.task(queueing_lock="enrich_cluster", pass_context=False)
async def enrich_cluster(timestamp: int) -> None:
    from app.cluster.clusterer import cluster_pending
    from app.nlp.enrich import enrich_pending

    # mehrere Runden pro Minute, solange Rückstau besteht
    for _ in range(5):
        n = await enrich_pending()
        res = await cluster_pending()
        if n or res["assigned"] or res["new_stories"]:
            log.info("enriched %d, clustered %s", n, res)
        if n == 0 and res["assigned"] + res["new_stories"] == 0:
            break
    # Live-Ticker: neue Artikel den Dossiers zuordnen (ohne LLM)
    from app.dossier.matcher import match_recent

    hits = await match_recent()
    if hits:
        log.info("dossier ticker: %s", hits)


@app.periodic(cron="*/15 * * * *")
@app.task(queueing_lock="rank_top", pass_context=False)
async def rank_top(timestamp: int) -> None:
    import asyncio

    from sqlalchemy.exc import DBAPIError

    from app.scoring.scorer import rank_top_stories

    for attempt in range(3):  # seltene Deadlocks mit parallelem Clustering: kurz warten und wiederholen
        try:
            log.info("top stories: %d", await rank_top_stories())
            break
        except DBAPIError as e:
            if "deadlock" not in str(e).lower() or attempt == 2:
                raise
            log.warning("rank_top: Deadlock, Versuch %d", attempt + 1)
            await asyncio.sleep(5)
    from app.cluster.grouping import refresh_all_groups

    await refresh_all_groups()


@app.periodic(cron="*/10 * * * *")
@app.task(queue="llm", queueing_lock="cluster_judge", pass_context=False)
async def cluster_judge(timestamp: int = 0, force: bool = False, override_budget: bool = False) -> None:
    """Option „KI-Feinzuordnung“ (cluster/judge.py): nur wenn eingeschaltet oder per „Jetzt prüfen“ (force)."""
    from app.cluster.judge import judge_pending
    from app.db.models import LlmSettings
    from app.db.session import SessionLocal

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        on = cfg.cluster_judge_enabled and cfg.enabled
    if on or force:
        log.info("cluster_judge: %s", await judge_pending(override_budget=override_budget))


@app.periodic(cron="7 * * * *")
@app.task(queueing_lock="merge_stories", pass_context=False)
async def merge_stories(timestamp: int) -> None:
    from app.cluster.clusterer import merge_pass

    log.info("merged stories: %d", await merge_pass())


@app.periodic(cron="23 * * * *")
@app.task(queue="llm", queueing_lock="creator_updates", pass_context=False)
async def creator_updates(timestamp: int) -> None:
    """Veröffentlichte Videos mit neueren Analysen abgleichen (app/creator/update.py); ohne neuere Analyse kein KI-Aufruf."""
    from app.creator.update import check_published

    n = await check_published()
    if n:
        log.info("creator updates: %d verglichen", n)


@app.periodic(cron="*/10 * * * *")  # prüft nur; ob analysiert wird, entscheidet der Zeitplan in den Einstellungen
@app.task(queueing_lock="analyze_stories", pass_context=False)
async def analyze_stories(timestamp: int) -> None:
    from app.llm.analysis import run_analysis_batch

    from app.llm.analysis import run_topic_reports

    log.info("analysis: %s", await run_analysis_batch())
    for tid in await run_topic_reports():
        await run_topic_analysis.defer_async(topic_id=tid)
        log.info("topic report %s queued", tid)
    from app.cluster.grouping import run_grouping

    try:
        res = await run_grouping()
        if "skipped" not in res:
            log.info("grouping: %s", res)
    except Exception:
        log.exception("grouping failed")

    from app.briefing.generate import run_scheduled

    try:
        res = await run_scheduled()
        if "skipped" not in res:
            log.info("briefing: %s", res)
    except Exception:
        log.exception("briefing failed")

    from app.dossier.update import run_due_updates

    for did in await run_due_updates():
        await run_dossier_update.defer_async(dossier_id=did)
        log.info("dossier update %s queued", did)


@app.task(queue="llm", pass_context=False)
async def run_topic_analysis(topic_id: int) -> None:
    from app.llm.topics import run

    try:
        await run(topic_id)
    except Exception as e:
        # nie in "running" hängen bleiben: Fehler sichtbar machen (Kosten verbucht structured_call selbst)
        log.exception("topic analysis %s failed", topic_id)
        from app.db.models import TopicAnalysis
        from app.db.session import SessionLocal

        async with SessionLocal() as s:
            ta = await s.get(TopicAnalysis, topic_id)
            if ta and ta.status in ("queued", "running"):
                ta.status, ta.error = "error", f"Interner Fehler: {type(e).__name__}"
                await s.commit()
        return
    log.info("topic analysis %s finished", topic_id)


@app.task(queue="llm", pass_context=False)
async def run_dossier_update(dossier_id: int, trigger: str = "auto", model: str | None = None, override_budget: bool = False) -> None:
    from app.dossier.update import update_dossier

    try:
        status, v, _ = await update_dossier(dossier_id, trigger=trigger, model=model, override_budget=override_budget)
        log.info("dossier %s update: %s%s", dossier_id, status, f" (Version {v.version})" if v else "")
    except Exception:
        log.exception("dossier %s update failed", dossier_id)


@app.task(queue="llm", pass_context=False)
async def run_claim_verification(message_id: int, override_budget: bool = False) -> None:
    """Belegprüfung einer Antwort im Modus „Behauptung prüfen“ (app/verify/claims.py)."""
    from app.verify.claims import verify_claim_answer

    try:
        await verify_claim_answer(message_id, override_budget)
    except Exception:
        log.exception("claim verification %s failed", message_id)


@app.task(queue="llm", pass_context=False)
async def run_verification(kind: str, analysis_id: int, override_budget: bool = False) -> None:
    """Belegprüfung einer Story- oder Themen-Analyse (app/verify/evidence.py)."""
    from app.verify.evidence import verify_analysis

    try:
        await verify_analysis(kind, analysis_id, override_budget)
    except Exception:
        log.exception("verification %s %s failed", kind, analysis_id)
    if kind == "story":
        from app.research.cited import link_studies

        try:
            await link_studies(analysis_id)
        except Exception:
            log.exception("cited studies %s failed", analysis_id)


@app.task(queue="llm", pass_context=False)
async def run_creator_check(output_id: int, neutrality: bool = False, override_budget: bool = False, areas: list[str] | None = None) -> None:
    """Belegprüfung eines Creator-Ergebnisses (app/creator/check.py), auf Wunsch mit Neutralitätsprüfung der eigenen Fassung;
    areas = nur Teilbereiche (z. B. die Bausteine eines neuen Storyboards)."""
    from app.creator.check import check_output

    try:
        await check_output(output_id, neutrality=neutrality, override_budget=override_budget, areas=areas)
    except Exception:
        log.exception("creator check %s failed", output_id)
        from app.db.models import CreatorOutput
        from app.db.session import SessionLocal

        async with SessionLocal() as s:
            x = await s.get(CreatorOutput, output_id)
            if x is not None and x.result and (x.result.get("check") or {}).get("status") == "pending":
                x.result = {**x.result, "check": {"status": "error"}}
                await s.commit()


@app.task(queue="llm", queueing_lock="grouping", pass_context=False)
async def run_grouping_job(force: bool = True, override_budget: bool = False) -> None:
    from app.cluster.grouping import run_grouping

    try:
        log.info("grouping (manuell): %s", await run_grouping(force=force, override_budget=override_budget))
    except Exception:
        log.exception("grouping failed")


@app.periodic(cron="*/2 * * * *")
@app.task(queueing_lock="media_thumbs", pass_context=False)
async def media_thumbs(timestamp: int) -> None:
    from app.media.thumbs import make_pending

    n = await make_pending()
    if n:
        log.info("thumbs: %d", n)


@app.periodic(cron="23 4 * * *")
@app.task(queueing_lock="media_cleanup", pass_context=False)
async def media_cleanup(timestamp: int) -> None:
    from app.media.thumbs import cleanup

    log.info("thumbs removed: %d", await cleanup())


@app.periodic(cron="* * * * *")  # prüft nur; der Takt steht in den Einstellungen (transcribe_every_min)
@app.task(queue="media", queueing_lock="transcribe", pass_context=False)
async def transcribe(timestamp: int) -> None:
    """Läuft im Container „media“ (eigene Queue, Speicherlimit)."""
    from app.media.transcripts import transcribe_pending

    res = await transcribe_pending()
    if res and any(res.values()):
        log.info("transcripts: %s", res)


@app.task(queue="media", pass_context=False)
async def render_creator_video(output_id: int, voice: bool = True, fmt: str = "9x16", story: bool = False) -> None:
    """Animiertes Video zu einem Creator-Ergebnis (app/creator/video.py) – im Container „media“ (CPU, Speicherlimit)."""
    from app.creator.video import render_output

    await render_output(output_id, with_voice=voice, fmt=fmt, story=story)


@app.task(queue="llm", pass_context=False)
async def run_briefing(briefing_id: int, model: str | None = None, override_budget: bool = False) -> None:
    """Manuelles Briefing (Zeitraum steht schon in der Zeile)."""
    from app.briefing.generate import generate
    from app.db.models import Briefing
    from app.db.session import SessionLocal

    async with SessionLocal() as s:
        b = await s.get(Briefing, briefing_id)
        if b is None:
            return
        start, end = b.period_start, b.period_end
    try:
        log.info("briefing %s: %s", briefing_id, await generate(start, end, trigger="manual", model=model, override_budget=override_budget, briefing_id=briefing_id))
    except Exception as e:
        log.exception("briefing %s failed", briefing_id)
        async with SessionLocal() as s:
            b = await s.get(Briefing, briefing_id)
            if b is not None and b.status == "running":
                b.status, b.error = "failed", f"{type(e).__name__}: {str(e)[:200]}"
                await s.commit()


@app.periodic(cron="40 4 * * *")
@app.task(queue="default", queueing_lock="retention", pass_context=False)
async def retention(timestamp: int) -> None:
    """Täglich: alte Volltexte kürzen, alte Briefings und erledigte Jobs löschen (Fristen in der App)."""
    from app.ops.retention import run_retention

    try:
        await run_retention()
    except Exception:
        log.exception("retention failed")


@app.periodic(cron="40 4 * * *")
@app.task(queue="llm", queueing_lock="entity_normalize", pass_context=False)
async def entity_normalize(timestamp: int = 0, force: bool = False, override_budget: bool = False) -> None:
    """Einblicke: neue häufige Namen per KI vereinheitlichen und einordnen (app/insights/entities.py), täglich."""
    from app.insights.entities import normalize_pending

    log.info("entity_normalize: %s", await normalize_pending(override_budget=override_budget))


@app.task(queue="llm", pass_context=False)
async def actor_relations(name: str, days: int = 30, override_budget: bool = False, level: str = "top", refresh: bool = False) -> None:
    """Einblicke: Beziehungen im Akteurs-Netzwerk per KI benennen, mit Belegprüfung (app/insights/relations.py)."""
    from app.insights.relations import describe

    try:
        await describe(name, days, override_budget, level=level, refresh=refresh)
    except Exception:
        log.exception("actor_relations %s failed", name)
        from app.db.session import SessionLocal
        from app.insights.relations import save

        from app.insights.relations import get_cached

        async with SessionLocal() as s:  # bestehende Beschreibungen behalten
            old = {k: v for k, v in (await get_cached(s, name, days) or {}).items() if k not in ("status", "progress", "stale")}
            await save(s, name, days, {**old, "status": "error", "detail": "Interner Fehler"})


@app.periodic(cron="25 */2 * * *")
@app.task(queueing_lock="build_networks", pass_context=False)
async def build_networks(timestamp: int = 0) -> None:
    """Einblicke: Gesamtnetz aller Akteure für 7 und 30 Tage vorberechnen (app/insights/global_net.py, ~1 min, kein LLM)."""
    from app.insights.global_net import rebuild

    await rebuild()

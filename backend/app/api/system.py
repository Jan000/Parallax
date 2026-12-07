"""Betrieb: Systemstatus, Backups, Datenaufbewahrung, Benachrichtigungen fürs Handy."""
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Briefing, Dossier, DossierVersion, LlmSettings
from app.db.session import get_session

router = APIRouter(tags=["system"])


@router.get("/system/status")
async def status(s: AsyncSession = Depends(get_session)):
    from app.ops.status import system_status

    cfg = await s.get(LlmSettings, 1)
    out = await system_status(s)
    out["settings"] = _settings(cfg)
    out["retention"] = {"last_run_at": cfg.retention_last_run_at, "last_status": cfg.retention_last_status}
    return out


def _settings(cfg: LlmSettings) -> dict:
    return {"backup_hour": cfg.backup_hour, "backup_keep_days": cfg.backup_keep_days, "fulltext_days": cfg.retention_fulltext_days,
            "briefings_days": cfg.retention_briefings_days, "jobs_days": cfg.retention_jobs_days}


class SystemSettings(BaseModel):
    backup_hour: int = Field(ge=0, le=23)
    backup_keep_days: int = Field(ge=1, le=365)
    fulltext_days: int = Field(ge=0, le=3650)
    briefings_days: int = Field(ge=0, le=3650)
    jobs_days: int = Field(ge=1, le=365)


@router.put("/settings/system")
async def put_settings(body: SystemSettings, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    if 0 < body.fulltext_days < 30:
        raise HTTPException(400, "Volltexte mindestens 30 Tage behalten (0 = nie kürzen)")
    cfg.backup_hour, cfg.backup_keep_days = body.backup_hour, body.backup_keep_days
    cfg.retention_fulltext_days, cfg.retention_briefings_days, cfg.retention_jobs_days = body.fulltext_days, body.briefings_days, body.jobs_days
    await s.commit()
    return _settings(cfg)


@router.post("/system/backup", status_code=202)
async def backup_now():
    """Backup sofort auslösen: Der Container „backup“ prüft jede Minute auf diese Markierung."""
    from app.ops.status import BACKUP_DIR

    if not BACKUP_DIR.exists():
        raise HTTPException(409, "Backup-Verzeichnis nicht eingebunden")
    (BACKUP_DIR / ".request").write_text(datetime.now(UTC).isoformat())
    return {"status": "requested"}


@router.post("/system/retention", status_code=200)
async def retention_now():
    from app.ops.retention import run_retention

    return await run_retention()


@router.get("/notifications")
async def notifications(since: datetime | None = None, s: AsyncSession = Depends(get_session)):
    """Neuigkeiten fürs Handy seit `since`: neue Stände von Dossiers mit Benachrichtigung, fertige Briefings."""
    since = since or datetime.now(UTC) - timedelta(hours=1)
    out = []
    rows = (await s.execute(
        select(DossierVersion, Dossier.name).join(Dossier, Dossier.id == DossierVersion.dossier_id)
        .where(Dossier.notify.is_(True), DossierVersion.created_at > since).order_by(DossierVersion.created_at)
    )).all()
    for v, name in rows:
        first = (v.changes_since_last or [{}])[0].get("text") if v.changes_since_last else None
        out.append({"type": "dossier", "id": v.dossier_id, "title": f"Dossier „{name}“: Stand {v.version}",
                    "text": first or v.status_summary[:200], "at": v.created_at})
    for b in (await s.scalars(select(Briefing).where(Briefing.status == "done", Briefing.heard_at.is_(None), Briefing.created_at > since)
                              .order_by(Briefing.created_at))).all():
        out.append({"type": "briefing", "id": b.id, "title": "Dein Briefing ist bereit", "text": f"{b.title or 'Briefing'} · ca. {b.minutes} Min.",
                    "at": b.created_at})
    # Veröffentlichte Videos, die durch eine neuere Analyse überholt sind (app/creator/update.py)
    from app.db.models import CreatorOutput

    for x in (await s.scalars(select(CreatorOutput).where(CreatorOutput.status == "published", CreatorOutput.freshness.is_not(None)))).all():
        found = (x.freshness or {}).get("found_at")
        if found and datetime.fromisoformat(found) > since:
            n = len(x.freshness.get("outdated") or [])
            out.append({"type": "creator", "id": x.id, "title": "Dein Video ist teilweise überholt",
                        "text": f"„{(x.result or {}).get('title', '')}“: {n} Aussage{'n' if n != 1 else ''} – Update-Kommentar vorbereitet.",
                        "at": datetime.fromisoformat(found)})
    return {"now": datetime.now(UTC), "items": out}

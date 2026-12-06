"""Grafiken als PNG zum Teilen (Story-Abdeckung, Themen-Zeitachse, Akteur-Berichterstattung)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.creator import charts
from app.db.models import Bubble, Story, StoryAnalysis, StoryBubbleCoverage, TopicAnalysis
from app.db.session import get_session

router = APIRouter(tags=["charts"])


def _png(data: bytes, name: str) -> Response:
    return Response(data, media_type="image/png", headers={"Content-Disposition": f'inline; filename="{name}.png"'})


@router.get("/stories/{story_id}/coverage.png")
async def story_coverage(story_id: int, s: AsyncSession = Depends(get_session)):
    st = await s.get(Story, story_id)
    if st is None:
        raise HTTPException(404)
    head = await s.scalar(select(StoryAnalysis.neutral_headline).where(StoryAnalysis.story_id == story_id).order_by(StoryAnalysis.version.desc()).limit(1))
    cov = {c.bubble_id: c for c in (await s.scalars(select(StoryBubbleCoverage).where(StoryBubbleCoverage.story_id == story_id))).all()}
    rows = []
    for b in (await s.scalars(select(Bubble).order_by(Bubble.sort))).all():
        c = cov.get(b.id)
        n = c.source_count if c else 0
        rows.append((b.name, b.color, float(n), f"{n} Quelle{'n' if n != 1 else ''} · {round((c.coverage_score if c else 0) * 100)} %" if n else "keine Berichte"))
    png = charts.bars(head or st.title or "Story", "Wer berichtet? Quellen je Medien-Bubble", rows,
                      f"Quelle: eigene Auswertung von {st.source_count} Medien ({st.article_count} Artikel), Stand {charts.stand()}. "
                      "% = Anteil der Quellen dieser Bubble, die berichten.")
    return _png(png, f"abdeckung-{story_id}")


@router.get("/topics/{topic_id}/timeline.png")
async def topic_timeline(topic_id: int, s: AsyncSession = Depends(get_session)):
    t = await s.get(TopicAnalysis, topic_id)
    if t is None or not t.result or not t.result.get("timeline"):
        raise HTTPException(404, "Keine Zeitachse")
    ev = [(e.get("date", ""), e.get("event", "")) for e in t.result["timeline"]]
    png = charts.timeline(t.result.get("title") or t.query, "Zeitachse", ev,
                          f"Quelle: Themen-Analyse über {len(t.article_ids or [])} Artikel verschiedener Medien, Stand {charts.stand()}.")
    return _png(png, f"zeitachse-{topic_id}")


@router.get("/actors/chart.png")
async def actor_chart(name: str = Query(min_length=2), days: int = Query(30, ge=1, le=365), s: AsyncSession = Depends(get_session)):
    from app.research import actors

    p = await actors.profile(s, name, days)
    colors = {b.name: b.color for b in (await s.scalars(select(Bubble))).all()}
    rows = [(bn, colors.get(bn), float(n), f"{n} Artikel") for bn, n in sorted(p["by_bubble"].items(), key=lambda x: -x[1])]
    png = charts.bars(name, f"Berichterstattung je Medien-Bubble · letzte {days} Tage", rows,
                      f"Quelle: eigene Auswertung, {p['mentions']} Artikel, Stand {charts.stand()}. Absolute Zahlen – Bubbles umfassen unterschiedlich viele Medien.")
    return _png(png, "akteur")

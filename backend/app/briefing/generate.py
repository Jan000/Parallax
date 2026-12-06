"""Audio-Briefings: neutrales Sprechskript über einen Zeitraum.

Ablauf: Material sammeln (wichtigste Storys mit neuen Artikeln im Zeitraum, je Story Schlagzeilen mehrerer Bubbles,
vorhandene Analyse-Zusammenfassungen, neue Dossier-Stände, Bezug zu Lieblingsthemen) → LLM schreibt Abschnitte
zum Vorlesen → die App spricht sie mit der Handy-TTS. Ohne Neues kein Briefing (und keine Kosten).

Zeitplan: feste Uhrzeiten (briefing_times) oder ein Stundentakt zwischen from/to; geprüft im 10-Minuten-Tick.
Eigenes Tagesbudget wie bei der Gruppierung; das Guthaben wird immer geprüft.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.db.models import (
    Article, Briefing, Bubble, Dossier, DossierVersion, FavoriteTopic, LlmSettings, LlmUsage, Source, Story, StoryAnalysis, StoryGroup,
)
from app.db.session import SessionLocal

log = logging.getLogger(__name__)
PURPOSE = "briefing"
MAX_STORIES = 24
MAX_PERIOD_H = 72
WORDS_PER_MIN = 140
_lock = asyncio.Lock()


class Section(BaseModel):
    heading: str = Field(description="Kurze Abschnittsüberschrift, z. B. „Das Wichtigste“, ein Dachthema oder „Kurz gemeldet“")
    text: str = Field(description="Sprechtext des Abschnitts: ganze Sätze, keine Listen, keine Links, keine Klammern")
    story_ids: list[int] = Field(default_factory=list, description="Nummern der behandelten Storys, z. B. [2978, 3271] für S2978 und S3271")


class BriefingOut(BaseModel):
    title: str = Field(description="Kurzer Titel des Briefings, z. B. „Abendbriefing: Haushaltsstreit und Nahost“")
    sections: list[Section]


SYSTEM_PROMPT = """Du schreibst ein neutrales Nachrichten-Briefing zum Anhören (es wird per Sprachausgabe vorgelesen).
Regeln:
- Nur Fakten aus dem gelieferten Material, nichts ergänzen. Keine eigene Wertung, keine Parteinahme für Bubbles oder Quellen.
- Gesprochene Sprache: kurze, klare Sätze, ganze Sätze statt Stichpunkte, keine Klammern, keine Links, keine Abkürzungen
  (schreibe „zum Beispiel“, „Prozent“, „Euro“ aus), Zahlen so, dass sie gut vorlesbar sind.
- Aufbau: Abschnitt „Das Wichtigste“ (die 2–4 wichtigsten Storys), dann Abschnitte je Dachthema oder Ressort, zum Schluss
  „Kurz gemeldet“. Neue Dossier-Stände bekommen einen eigenen Abschnitt „Aus deinen Dossiers“.
- Wo die Bubbles unterschiedlich berichten (andere Schwerpunkte, andere Wortwahl, eine Seite berichtet kaum), sag das kurz und
  neutral, z. B. „Während öffentlich-rechtliche Medien vor allem … betonen, stellen alternative Medien rechts … in den Vordergrund.“
- Behauptungen als solche kennzeichnen („laut …“, „nach Angaben von …“). Quellen mit Namen nennen, wenn es hilft.
- Lieblingsthemen des Hörers (markiert mit ★) bevorzugt aufnehmen.
- Begrüße kurz mit Tageszeit und Zeitraum, verabschiede dich mit einem Satz. Den Hörer duzen.
- Gib in jedem Abschnitt unter story_ids die Nummern ALLER darin behandelten Storys an (aus „S2978“ wird 2978). Die App
  verlinkt darüber die Storys; Abschnitte ohne Story (Begrüßung, Dossiers) bekommen eine leere Liste.
- Uhrzeiten natürlich sprechen („seit heute Vormittag“, „seit gestern Abend“) statt Minutenangaben.
- Halte die Ziellänge ungefähr ein."""


def _fmt(dt: datetime) -> str:
    from app.llm.budget import TZ

    return dt.astimezone(TZ).strftime("%d.%m. %H:%M")


async def spent_today(s) -> Decimal:
    from app.llm.budget import period_starts

    day0, _ = period_starts()
    v = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0))
    return Decimal(str(v or 0))


async def collect(s, cfg: LlmSettings, start: datetime, end: datetime) -> dict:
    """Material für den Zeitraum. Rückgabe: {"stories": [...], "dossiers": [...], "prompt": str}."""
    # Storys mit neuen Artikeln im Zeitraum
    new_counts = (
        select(Article.story_id, func.count().label("n"))
        .where(Article.fetched_at >= start, Article.fetched_at < end, Article.story_id.is_not(None), Article.state != "duplicate")
        .group_by(Article.story_id)
        .subquery()
    )
    q = (
        select(Story, new_counts.c.n, StoryGroup.label)
        .join(new_counts, new_counts.c.story_id == Story.id)
        .outerjoin(StoryGroup, StoryGroup.id == Story.group_id)
        .where(Story.status == "active", Story.source_count >= 2)
    )
    if cfg.briefing_categories:
        q = q.where(Story.category.in_(cfg.briefing_categories))
    rows = (await s.execute(q.order_by((Story.relevance_score + func.least(new_counts.c.n, 20) * 0.02).desc()).limit(MAX_STORIES * 2))).all()

    favs = [f.query.lower() for f in (await s.scalars(select(FavoriteTopic))).all()] if cfg.briefing_favorites else []
    bubbles = {b.id: b for b in (await s.scalars(select(Bubble))).all()}

    def fav(st: Story, label: str | None) -> bool:
        hay = " ".join([st.title or "", label or "", " ".join(st.top_entities or [])]).lower()
        return any(f in hay for f in favs)

    # Favoriten nach vorn holen, dann auf MAX_STORIES kürzen
    rows = sorted(rows, key=lambda r: (not fav(r[0], r[2])))[:MAX_STORIES] if favs else rows[:MAX_STORIES]
    ids = [r[0].id for r in rows]
    analyses: dict[int, StoryAnalysis] = {}
    if ids:
        sub = select(StoryAnalysis.story_id, func.max(StoryAnalysis.id).label("mid")).where(StoryAnalysis.story_id.in_(ids)).group_by(StoryAnalysis.story_id).subquery()
        for a in (await s.scalars(select(StoryAnalysis).join(sub, StoryAnalysis.id == sub.c.mid))).all():
            analyses[a.story_id] = a
    # je Story bis zu 5 Schlagzeilen aus verschiedenen Bubbles (neueste zuerst)
    heads: dict[int, list[str]] = {i: [] for i in ids}
    seen_bubble: dict[int, set[int]] = {i: set() for i in ids}
    if ids:
        arts = (
            await s.execute(
                select(Article.story_id, Article.title, Source.name, Source.bubble_id)
                .join(Source, Source.id == Article.source_id)
                .where(Article.story_id.in_(ids), Article.fetched_at >= start - timedelta(hours=12), Article.state != "duplicate")
                .order_by(Article.fetched_at.desc())
            )
        ).all()
        for sid, title, src, bid in arts:
            if len(heads[sid]) < 5 and bid not in seen_bubble[sid]:
                seen_bubble[sid].add(bid)
                heads[sid].append(f"[{bubbles[bid].name if bid in bubbles else '?'}] {src}: {title}")

    stories = []
    lines = []
    for st, n, label in rows:
        a = analyses.get(st.id)
        title = a.neutral_headline if a else (st.title or "")
        stories.append({"id": st.id, "title": title})
        block = [f"S{st.id}{' ★' if favs and fav(st, label) else ''} · {title}",
                 f"  Ressort: {st.category or 'nicht eingeordnet'}" + (f" · Dachthema: {label}" if label else "")
                 + f" · {st.source_count} Quellen, {st.bubble_count} Bubbles · {n} neue Artikel im Zeitraum"
                 + (" · Top-Story" if st.is_top else "")
                 + ({"left": " · kaum Berichte aus dem linken Spektrum", "right": " · kaum Berichte aus dem rechten Spektrum"}.get(st.blindspot_side or "", "") if st.blindspot_score else "")]
        if a and a.summary:
            block.append(f"  Analyse ({_fmt(a.created_at)}): {a.summary[:700]}")
        block += [f"  - {h}" for h in heads.get(st.id, [])]
        lines.append("\n".join(block))

    dossiers = []
    if cfg.briefing_dossiers:
        vs = (
            await s.execute(
                select(DossierVersion, Dossier.name).join(Dossier, Dossier.id == DossierVersion.dossier_id)
                .where(DossierVersion.created_at >= start, DossierVersion.created_at < end).order_by(DossierVersion.created_at.desc())
            )
        ).all()
        done_ids: set[int] = set()
        for v, name in vs:
            if v.dossier_id in done_ids:
                continue
            done_ids.add(v.dossier_id)
            ch = "; ".join(c.get("text", "") for c in (v.changes_since_last or [])[:5])
            dossiers.append({"id": v.dossier_id, "name": name})
            lines.append(f"DOSSIER „{name}“ (Stand {v.version}): {v.status_summary[:600]}" + (f"\n  Neu: {ch}" if ch else ""))

    prompt = "\n\n".join(lines)
    return {"stories": stories, "dossiers": dossiers, "material": prompt}


def build_user(material: str, start: datetime, end: datetime, minutes: int, now: datetime) -> str:
    from app.llm.budget import TZ

    h = now.astimezone(TZ).hour
    tod = "Morgen" if h < 11 else "Mittag" if h < 14 else "Nachmittag" if h < 18 else "Abend"
    words = minutes * WORDS_PER_MIN
    return (f"Zeitraum: {_fmt(start)} bis {_fmt(end)} (jetzt ist {tod}, {now.astimezone(TZ).strftime('%A, %d.%m.%Y')}).\n"
            f"Ziellänge: etwa {words} Wörter (≈ {minutes} Minuten gesprochen).\n\nMATERIAL\n\n{material}")


async def _period(s, cfg: LlmSettings, end: datetime) -> datetime:
    """Seit dem letzten Briefing (höchstens MAX_PERIOD_H, mindestens 1 h; ohne Vorgänger: 24 h)."""
    last = await s.scalar(select(func.max(Briefing.period_end)).where(Briefing.status.in_(("done", "empty")), Briefing.trigger == "auto"))
    start = last or end - timedelta(hours=24)
    start = max(start, end - timedelta(hours=MAX_PERIOD_H))
    return min(start, end - timedelta(hours=1))


def due(cfg: LlmSettings, now_local: datetime, last_local: datetime | None) -> bool:
    from app.llm import schedule

    if cfg.briefing_interval_h:
        return schedule.due_slot(now_local, cfg.briefing_from_hour, cfg.briefing_to_hour, cfg.briefing_interval_h * 60, last_local) is not None
    for t in cfg.briefing_times or []:
        try:
            hh, mm = (int(x) for x in t.split(":"))
        except ValueError:
            continue
        slot = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if slot <= now_local < slot + timedelta(minutes=schedule.TICK_MIN) and (last_local is None or last_local < slot):
            return True
    return False


def next_run(cfg: LlmSettings, now_local: datetime, last_local: datetime | None) -> datetime | None:
    from app.llm import schedule

    if cfg.briefing_interval_h:
        return schedule.next_run(now_local, cfg.briefing_from_hour, cfg.briefing_to_hour, cfg.briefing_interval_h * 60, last_local)
    cands = []
    for d in range(2):
        for t in cfg.briefing_times or []:
            try:
                hh, mm = (int(x) for x in t.split(":"))
            except ValueError:
                continue
            slot = (now_local + timedelta(days=d)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if slot + timedelta(minutes=schedule.TICK_MIN) > now_local and (last_local is None or last_local < slot):
                cands.append(slot)
    return min(cands) if cands else None


async def run_scheduled() -> dict:
    """Im 10-Minuten-Tick: legt bei fälligem Termin ein Briefing an."""
    from app.llm.budget import TZ

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if cfg is None or not cfg.briefing_enabled or not cfg.enabled:
            return {"skipped": "aus"}
        now = datetime.now(UTC)
        last = cfg.briefing_last_run_at.astimezone(TZ) if cfg.briefing_last_run_at else None
        if not due(cfg, now.astimezone(TZ), last):
            return {"skipped": "nicht fällig"}
        cfg.briefing_last_run_at = now
        start = await _period(s, cfg, now)
        await s.commit()
    return await generate(start, now, trigger="auto")


async def generate(start: datetime, end: datetime, *, trigger: str = "auto", model: str | None = None, override_budget: bool = False,
                   briefing_id: int | None = None) -> dict:
    async with _lock:
        return await _generate(start, end, trigger, model, override_budget, briefing_id)


async def _generate(start, end, trigger, model, override_budget, briefing_id) -> dict:
    from app.llm.client import api_key_configured, structured_call
    from app.llm.quote import expected_output

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        b = await s.get(Briefing, briefing_id) if briefing_id else None
        if b is None:
            b = Briefing(trigger=trigger, period_start=start, period_end=end, status="running", minutes=cfg.briefing_minutes)
            s.add(b)
            await s.flush()
        model = model or cfg.briefing_model
        b.model = model

        async def finish(status: str, msg: str | None = None) -> dict:
            b.status, b.error = status, msg
            if trigger == "auto":
                cfg.briefing_last_status = msg or status
            await s.commit()
            return {"id": b.id, "status": status, "detail": msg}

        if not api_key_configured():
            return await finish("failed", "Kein API-Key auf dem Server")
        spent = await spent_today(s)
        if not override_budget and spent >= cfg.briefing_daily_budget_eur:
            return await finish("failed", f"Tagesbudget erreicht ({spent:.3f} € von {cfg.briefing_daily_budget_eur:.2f} €)")
        mat = await collect(s, cfg, start, end)
        if not mat["stories"] and not mat["dossiers"]:
            return await finish("empty", "Keine neuen Meldungen im Zeitraum")
        user = build_user(mat["material"], start, end, b.minutes, datetime.now(UTC))
        exp_out, _ = await expected_output(s, PURPOSE, model, None, b.minutes * WORDS_PER_MIN * 2)
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=BriefingOut, purpose=PURPOSE, ref_id=b.id, model=model,
            max_tokens=b.minutes * WORDS_PER_MIN * 3 + 6000, effort="low", expected_output_tokens=exp_out,
            budget_mode="ignore",  # eigenes Tagesbudget (oben geprüft); Guthaben wird weiterhin geprüft
        )
        b.cost_eur = res.cost_eur or Decimal(0)
        if res.status != "ok" or not res.parsed:
            return await finish("failed", f"{res.status}: {res.detail or ''}".strip())
        out: BriefingOut = res.parsed
        valid = {x["id"] for x in mat["stories"]}
        b.title = out.title.strip()[:200]
        b.sections = [{"heading": x.heading.strip(), "text": x.text.strip(), "story_ids": [i for i in x.story_ids if i in valid]} for x in out.sections]
        b.story_ids = sorted({i for x in b.sections for i in x["story_ids"]})
        r = await finish("done", f"{len(b.sections)} Abschnitte · {float(b.cost_eur):.4f} €" if trigger == "auto" else None)
        log.info("briefing %s: %s", b.id, r)
        return r


async def preview(start: datetime, end: datetime, minutes: int | None = None) -> dict:
    """Material + Kostenangebot je Modell für ein manuelles Briefing (keine Kosten)."""
    from app.llm.client import api_key_configured
    from app.llm.credit import credit_state
    from app.llm.pricing import DEFAULT_PRICES
    from app.llm.quote import quote_models

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        minutes = minutes or cfg.briefing_minutes
        mat = await collect(s, cfg, start, end)
        user = build_user(mat["material"], start, end, minutes, datetime.now(UTC))
        quotes = (await quote_models(s, cfg, list(DEFAULT_PRICES), system=SYSTEM_PROMPT, user=user, schema=BriefingOut, purpose=PURPOSE,
                                     default_output=minutes * WORDS_PER_MIN * 2, max_tokens=minutes * WORDS_PER_MIN * 3 + 6000)
                  if (mat["stories"] or mat["dossiers"]) else [])
        credit = await credit_state(s, cfg)
        rest = max(cfg.briefing_daily_budget_eur - await spent_today(s), Decimal(0))
        return {
            "stories": len(mat["stories"]), "dossiers": len(mat["dossiers"]), "minutes": minutes,
            "default_model": cfg.briefing_model,
            "quotes": [{**q.dict(), "credit_ok": credit.allows(Decimal(str(q.max_usd))), "within_budget": Decimal(str(q.expected_eur)) <= rest} for q in quotes],
            "budget_remaining_eur": float(rest), "api_key_configured": api_key_configured(),
        }


async def status(s, cfg: LlmSettings) -> dict:
    from app.llm.budget import TZ

    now = datetime.now(UTC).astimezone(TZ)
    last = cfg.briefing_last_run_at.astimezone(TZ) if cfg.briefing_last_run_at else None
    per = await s.scalar(select(func.avg(Briefing.cost_eur)).where(Briefing.status == "done"))
    runs = len(cfg.briefing_times or []) if not cfg.briefing_interval_h else max(0, (cfg.briefing_to_hour - cfg.briefing_from_hour) // cfg.briefing_interval_h)
    return {
        "last_run_at": cfg.briefing_last_run_at, "last_status": cfg.briefing_last_status,
        "next_run_at": next_run(cfg, now, last) if cfg.briefing_enabled else None,
        "spent_today_eur": float(await spent_today(s)), "cost_per_briefing_eur": float(per) if per else None, "runs_per_day": runs,
        "unheard": await s.scalar(select(func.count()).where(Briefing.status == "done", Briefing.heard_at.is_(None))) or 0,
    }

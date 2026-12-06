"""Lebendes Dossier: inkrementelle Updates per LLM.

Eingabe: letzter Stand (kompakt, mit Kurz-IDs F1…/N1…) + nur die neuen Artikel seit dem letzten Update (A1…).
Ausgabe: neuer Lagetext, Änderungen, fortgeschriebene Fakten/Narrative (Verweis auf alte Einträge per Kurz-ID,
deren Quellen erhalten bleiben), neue Zeitachsen-Ereignisse, offene Fragen. Ohne neue Artikel kein Update.
"""

import logging
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.db.models import Article, Bubble, Dossier, DossierTicker, DossierVersion, LlmSettings, Source
from app.db.session import SessionLocal
from app.llm.client import CallResult, api_key_configured, structured_call

log = logging.getLogger(__name__)

BODY_CHARS = 1200
MAX_TOKENS = 32000
DEFAULT_OUTPUT = 6000


class Change(BaseModel):
    text: str = Field(description="Was ist seit dem letzten Stand neu oder anders")
    refs: list[str] = Field(description="Kurz-IDs der neuen Artikel, z. B. ['A2','A7']")


class DFact(BaseModel):
    text: str = Field(description="Gesicherte Tatsache, nüchtern formuliert")
    refs: list[str] = Field(description="Kurz-IDs neuer belegender Artikel (A…); leer, wenn nur der alte Eintrag belegt")
    prev: str = Field(description="Kurz-ID des fortgeschriebenen bisherigen Fakts (F…), leer wenn neu")


class Position(BaseModel):
    bubble: str = Field(description="Bubble-Slug aus der Liste")
    position: str = Field(description="Wie diese Bubble die Frage darstellt oder bewertet")


class Narrative(BaseModel):
    claim: str = Field(description="Umstrittene Behauptung oder Deutung")
    positions: list[Position]
    refs: list[str] = Field(description="Kurz-IDs neuer Artikel (A…)")
    prev: str = Field(description="Kurz-ID des fortgeschriebenen bisherigen Narrativs (N…), leer wenn neu")


class TEvent(BaseModel):
    date: str = Field(description="Datum TT.MM.JJJJ (oder Zeitraum)")
    event: str
    refs: list[str]


class DossierUpdateOut(BaseModel):
    status_summary: str = Field(description="Aktueller Stand insgesamt, 4–8 Sätze, vollständig neu formuliert")
    changes_since_last: list[Change] = Field(description="Neues seit dem letzten Stand (beim ersten Stand: die wichtigsten Entwicklungen)")
    confirmed_facts: list[DFact] = Field(description="Vollständige, fortgeschriebene Liste gesicherter Fakten, höchstens 15")
    contested_narratives: list[Narrative] = Field(description="Umstrittene Behauptungen/Deutungen mit Positionen der Bubbles, höchstens 6")
    new_timeline_events: list[TEvent] = Field(description="Nur NEUE Ereignisse aus den neuen Artikeln")
    open_questions: list[str] = Field(description="Vollständige, fortgeschriebene Liste offener Fragen, höchstens 6")


SYSTEM_PROMPT = """Du führst ein lebendes, neutrales Dossier zu einem Thema. Du erhältst den bisherigen Stand des Dossiers und die NEUEN Artikel verschiedener Medien seit dem letzten Update. Jeder Artikel gehört zu einer Medien-Bubble (politisch-publizistisches Spektrum).

Schreibe das Dossier fort:
- Stütze dich ausschließlich auf den bisherigen Stand und die neuen Artikel. Ergänze kein Wissen von außen.
- „Aktueller Stand“: vollständig neu formuliert, so dass er ohne frühere Versionen verständlich ist.
- „Neu seit dem letzten Stand“: nur, was die neuen Artikel tatsächlich Neues bringen. Keine Wiederholungen.
- Fakten: Übernimm noch gültige bisherige Fakten mit ihrer Kurz-ID in „prev“ (gern präzisiert), streiche überholte, ergänze neue. Ein Fakt braucht mehrere unabhängige Quellen oder eine Primärquelle; Einzelmeldungen und Strittiges gehören zu den Narrativen.
- Narrative: Was ist umstritten, und wie stellen die Bubbles es jeweils dar? Bewerte keine Bubble als besser oder schlechter.
- Zeitachse: nur neue Ereignisse mit Datum.
- Verweise auf Artikel nur über Kurz-IDs (A1 …), auf bisherige Einträge über F…/N…. Erfinde keine IDs und keine Links.
- Schreibe auf Deutsch, sachlich und knapp."""


def _date_key(s: str) -> tuple:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s or "")
    return (int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else (9999, 0, 0)


async def _last_version(s, dossier_id: int) -> DossierVersion | None:
    return await s.scalar(select(DossierVersion).where(DossierVersion.dossier_id == dossier_id).order_by(DossierVersion.version.desc()).limit(1))


async def _new_articles(s, d: Dossier, last: DossierVersion | None) -> list[tuple]:
    since = last.created_at if last else datetime.now(UTC) - timedelta(days=d.days_initial)
    rows = (
        await s.execute(
            select(Article, Source.name, Bubble.slug, DossierTicker.match_score)
            .join(DossierTicker, DossierTicker.article_id == Article.id)
            .join(Source, Source.id == Article.source_id)
            .join(Bubble, Bubble.id == Source.bubble_id)
            .where(DossierTicker.dossier_id == d.id, or_(Article.fetched_at > since, DossierTicker.matched_at > since))
            .order_by(DossierTicker.match_score.desc(), Article.published_at.desc().nulls_last())
        )
    ).all()
    return [tuple(r) for r in rows]


def _balanced(rows: list[tuple], n: int) -> list[tuple]:
    """Je Bubble reihum, Volltexte bevorzugt, jede Quelle zunächst nur einmal."""
    by_bubble: dict[str, list] = defaultdict(list)
    for r in sorted(rows, key=lambda r: r[0].is_teaser_only):
        by_bubble[r[2]].append(r)
    picked, seen_src, seen_ids = [], defaultdict(int), set()
    for per_source in (1, 2, 4):
        progress = True
        while progress and len(picked) < n:
            progress = False
            for lst in by_bubble.values():
                for r in lst:
                    if r[0].id not in seen_ids and seen_src[r[0].source_id] < per_source:
                        picked.append(r)
                        seen_ids.add(r[0].id)
                        seen_src[r[0].source_id] += 1
                        progress = True
                        break
                if len(picked) >= n:
                    break
    return sorted(picked, key=lambda r: r[0].published_at or r[0].fetched_at)


def build_prompt(d: Dossier, bubbles: list[Bubble], last: DossierVersion | None, picked: list[tuple]) -> tuple[str, dict[str, int], dict[str, dict]]:
    ref_map: dict[str, int] = {}
    prev_map: dict[str, dict] = {}
    parts = [f"Dossier: {d.name}"]
    if d.description:
        parts.append(f"Beschreibung: {d.description}")
    parts.append("\nBubbles (Slug – Name):")
    parts += [f"- {b.slug} – {b.name}" for b in bubbles]
    if last:
        parts.append(f"\nBISHERIGER STAND (Version {last.version} vom {last.created_at:%d.%m.%Y %H:%M}):\nAktueller Stand: {last.status_summary}")
        parts.append("Fakten:")
        for i, f in enumerate(last.confirmed_facts, 1):
            prev_map[f"F{i}"] = f
            parts.append(f"[F{i}] {f.get('text')}")
        parts.append("Narrative:")
        for i, n in enumerate(last.contested_narratives, 1):
            prev_map[f"N{i}"] = n
            pos = "; ".join(f"{p.get('bubble')}: {p.get('position')}" for p in n.get("positions", []))
            parts.append(f"[N{i}] {n.get('claim')} ({pos})")
        if last.timeline:
            parts.append("Letzte Ereignisse der Zeitachse: " + " | ".join(f"{e.get('date')}: {e.get('event')}" for e in last.timeline[-8:]))
        if last.open_questions:
            parts.append("Offene Fragen: " + " | ".join(last.open_questions))
    else:
        parts.append(f"\nEs gibt noch keinen Stand: Lege das Dossier aus den Artikeln der letzten {d.days_initial} Tage neu an.")
    parts.append("\nNEUE ARTIKEL:")
    for i, (a, src_name, bubble_slug, _score) in enumerate(picked, 1):
        ref = f"A{i}"
        ref_map[ref] = a.id
        when = (a.published_at or a.fetched_at).strftime("%d.%m.%Y %H:%M")
        body = (a.body_text or "")[:BODY_CHARS]
        parts.append(
            f"\n[{ref}] {src_name} | Bubble: {bubble_slug} | {when}{' | NUR TEASER' if a.is_teaser_only else ''}\n"
            f"Titel: {a.title}\n" + (f"Vorspann: {a.lead}\n" if a.lead else "") + (f"Text (Auszug): {body}\n" if body else "")
        )
    return "\n".join(parts), ref_map, prev_map


def _ids(refs: list[str], ref_map: dict[str, int]) -> list[int]:
    return [ref_map[r] for r in refs if r in ref_map]


def merge_result(out: DossierUpdateOut, last: DossierVersion | None, ref_map: dict[str, int], prev_map: dict[str, dict], slugs: set[str]) -> dict:
    """LLM-Ausgabe → gespeicherter Stand (Kurz-IDs aufgelöst, Quellen fortgeschriebener Einträge übernommen)."""
    def carried(prev: str) -> list[int]:
        return list(prev_map.get(prev.strip(), {}).get("article_ids", [])) if prev else []

    facts = [
        {"text": f.text.strip(), "article_ids": list(dict.fromkeys(carried(f.prev) + _ids(f.refs, ref_map))), "new": not f.prev.strip()}
        for f in out.confirmed_facts
    ]
    narratives = [
        {
            "claim": n.claim.strip(),
            "positions": [p.model_dump() for p in n.positions if p.bubble in slugs],
            "article_ids": list(dict.fromkeys(carried(n.prev) + _ids(n.refs, ref_map))),
            "new": not n.prev.strip(),
        }
        for n in out.contested_narratives
    ]
    new_events = [{"date": e.date, "event": e.event, "article_ids": _ids(e.refs, ref_map), "new": True} for e in out.new_timeline_events]
    old_events = [{**e, "new": False} for e in (last.timeline if last else [])]
    timeline = sorted(old_events + new_events, key=lambda e: _date_key(e.get("date", "")))
    return {
        "status_summary": out.status_summary.strip(),
        "changes_since_last": [{"text": c.text, "article_ids": _ids(c.refs, ref_map)} for c in out.changes_since_last],
        "confirmed_facts": facts,
        "contested_narratives": narratives,
        "timeline": timeline,
        "open_questions": [q for q in out.open_questions if q.strip()],
    }


async def _prepare(s, dossier_id: int):
    d = await s.get(Dossier, dossier_id)
    if d is None:
        return None
    bubbles = list((await s.scalars(select(Bubble).order_by(Bubble.sort))).all())
    last = await _last_version(s, d.id)
    rows = await _new_articles(s, d, last)
    picked = _balanced(rows, d.max_articles)
    user, ref_map, prev_map = build_prompt(d, bubbles, last, picked)
    return d, bubbles, last, rows, picked, user, ref_map, prev_map


async def preview(dossier_id: int) -> dict | None:
    """Neue Artikel seit dem letzten Stand + Kostenangebot je Modell (keine Kosten)."""
    from app.llm.budget import budget_state
    from app.llm.credit import credit_state
    from app.llm.pricing import DEFAULT_PRICES
    from app.llm.quote import quote_models

    async with SessionLocal() as s:
        prep = await _prepare(s, dossier_id)
        if prep is None:
            return None
        d, _b, last, rows, picked, user, _r, _p = prep
        cfg = await s.get(LlmSettings, 1)
        quotes = (
            await quote_models(s, cfg, list(DEFAULT_PRICES), system=SYSTEM_PROMPT, user=user, schema=DossierUpdateOut,
                               purpose="dossier_update", default_output=DEFAULT_OUTPUT, max_tokens=MAX_TOKENS)
            if picked else []
        )
        credit = await credit_state(s, cfg)
        budget = await budget_state(s, cfg)
        rest = max(min(budget.daily_budget - budget.spent_day, budget.monthly_budget - budget.spent_month), Decimal(0))
        return {
            "new_articles": len(rows),
            "selected_articles": len(picked),
            "since": last.created_at if last else None,
            "default_model": d.model or cfg.primary_model,
            "quotes": [
                {**q.dict(), "credit_ok": credit.allows(Decimal(str(q.max_usd))), "within_budget": budget.level != "blocked" and Decimal(str(q.expected_eur)) <= rest}
                for q in quotes
            ],
            "credit_remaining_usd": float(credit.remaining_usd) if credit.remaining_usd is not None else None,
            "credit_configured": credit.configured,
            "budget_remaining_eur": float(rest),
            "api_key_configured": api_key_configured(),
        }


async def update_dossier(dossier_id: int, *, trigger: str = "auto", model: str | None = None, override_budget: bool = False) -> tuple[str, DossierVersion | None, CallResult | None]:
    """Neue Version erzeugen. Rückgabe (status, version, call): status ok | no_news | blocked | error | refused | truncated."""
    from app.llm.quote import expected_output

    started = datetime.now(UTC)  # Stichtag: alles danach Abgerufene/Zugeordnete gilt beim nächsten Update als neu
    async with SessionLocal() as s:
        prep = await _prepare(s, dossier_id)
        if prep is None:
            return "error", None, None
        d, bubbles, last, _rows, picked, user, ref_map, prev_map = prep
        d.last_update_at = datetime.now(UTC)
        if not picked:
            d.last_update_status, d.last_update_detail = "no_news", "Keine neuen Artikel seit dem letzten Stand"
            await s.commit()
            return "no_news", None, None
        cfg = await s.get(LlmSettings, 1)
        model = model or d.model
        exp_out, _ = await expected_output(s, "dossier_update", model or cfg.primary_model, None, DEFAULT_OUTPUT)
        res = await structured_call(
            s, cfg, system=SYSTEM_PROMPT, user=user, schema=DossierUpdateOut, purpose="dossier_update", ref_id=d.id,
            model=model, max_tokens=MAX_TOKENS, effort=d.effort or "medium", expected_output_tokens=exp_out,
            budget_mode="ignore" if (override_budget and model) else ("enforce" if model else "auto"),
        )
        if res.status != "ok" or not res.parsed:
            d.last_update_status, d.last_update_detail = res.status, res.detail
            await s.commit()
            return res.status, None, res
        d.last_update_status, d.last_update_detail = "ok", None
        merged = merge_result(res.parsed, last, ref_map, prev_map, {b.slug for b in bubbles})
        version = (await s.scalar(select(func.max(DossierVersion.version)).where(DossierVersion.dossier_id == d.id)) or 0) + 1
        v = DossierVersion(
            dossier_id=d.id, version=version, model=res.model or model or cfg.primary_model, input_article_ids=list(ref_map.values()),
            trigger=trigger, new_article_count=len(picked), created_at=started, cost_eur=res.cost_eur, usage_id=res.usage_id, thinking=res.thinking, **merged,
        )
        s.add(v)
        await s.commit()
        await s.refresh(v)
        return "ok", v, res


async def run_due_updates() -> list[int]:
    """Fällige automatische Updates (Takt je Dossier wie bei Lageberichten); liefert Dossier-IDs für Jobs."""
    from app.llm import schedule
    from app.llm.budget import TZ

    due = []
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not cfg or not cfg.enabled or not api_key_configured():
            return []
        now = datetime.now(UTC).astimezone(TZ)
        for d in (await s.scalars(select(Dossier).where(Dossier.auto_update))).all():
            last = d.last_update_at.astimezone(TZ) if d.last_update_at else None
            if schedule.report_due(now, d.update_hour, d.update_interval_h, last):
                d.last_update_at = datetime.now(UTC)  # sofort markieren, damit kein zweiter Job entsteht
                due.append(d.id)
        await s.commit()
    return due

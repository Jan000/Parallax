"""Namensregister für die Einblicke: Art (Person, Partei, Ort …) und Normalform je erkanntem Namen.

Quellen: 1. spaCy-Label (kostenlos, bei der Anreicherung mitgeschrieben), 2. KI-Aufbereitung (Haiku, täglich für
neue häufige Namen): vereinheitlicht Schreibweisen („Netanyahu“ → „Benjamin Netanjahu“, „Saxony-Anhalt“ →
„Sachsen-Anhalt“, „Deutschen Bundestag“ → „Bundestag“) und sortiert Bruchstücke aus („Tragendes“, „eigenen Partei“).
Die KI erfindet keine Namen: Eine Normalform wird nur übernommen, wenn sie selbst als Name im Bestand vorkommt
oder sich nur in Groß-/Kleinschreibung bzw. Beugung vom Original unterscheidet (`accept_canonical`).
"""
from __future__ import annotations

import logging
import unicodedata
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select, text

log = logging.getLogger(__name__)

KINDS = ("person", "party", "organization", "place", "event", "role", "other", "noise")
NER_KIND = {"PER": "person", "ORG": "organization", "LOC": "place", "NORP": "other", "EVENT": "event"}
# Arten, die in Netzwerken und Namenslisten nicht als eigene Knoten erscheinen
HIDDEN = {"noise", "role"}

MODEL = "claude-haiku-5-5"
BATCH = 120
MIN_MENTIONS = 5  # nur Namen, die im Zeitraum wenigstens so oft vorkommen, werden aufbereitet


def _fold(x: str) -> str:
    """Vergleichsform: klein, ohne Akzente, ohne Bindestriche/Leerzeichen-Unterschiede."""
    x = unicodedata.normalize("NFKD", x.lower())
    return "".join(ch for ch in x if not unicodedata.combining(ch)).replace("-", " ").replace("  ", " ").strip()


def accept_canonical(name: str, canonical: str | None, known: set[str]) -> str:
    """Normalform der KI nur übernehmen, wenn sie belegt ist (kommt im Bestand vor) oder nur eine Variante ist."""
    c = (canonical or "").strip()
    if not c or c == name:
        return name
    if _fold(c) == _fold(name) or c.lower() in known:
        return c
    # Beugung/Kürzung: „Deutschen Bundestag“ → „Bundestag“ (Normalform steckt im Original)
    if len(c) >= 3 and _fold(c) in _fold(name):
        return c
    return name


def kind_of(ner_label: str | None, ai_kind: str | None) -> str | None:
    return ai_kind or NER_KIND.get(ner_label or "")


async def load_map(s, names: list[str]) -> dict[str, tuple[str, str | None]]:
    """Name → (Normalform, Art) für die übergebenen Schreibweisen; unbekannte fehlen im Ergebnis."""
    if not names:
        return {}
    rows = (await s.execute(text(
        "select name, canonical, kind, ner_label from entity_names where name = any(:n)"), {"n": list(set(names))})).all()
    out = {}
    for name, canonical, kind, label in rows:
        out[name] = (canonical or name, kind_of(label, kind))
    return out


# ---------------------------------------------------------------- KI-Aufbereitung
class EntItem(BaseModel):
    name: str = Field(description="Der Name genau wie übergeben")
    canonical: str = Field(description="Normalform: deutsche Standardschreibweise im Nominativ, bei eindeutigen Personen der volle Name")
    kind: Literal["person", "party", "organization", "place", "event", "role", "other", "noise"]


class EntOut(BaseModel):
    items: list[EntItem]


SYSTEM = """Du bereitest automatisch erkannte Namen aus deutschsprachigen Nachrichtenartikeln für eine Netzwerkgrafik auf.
Für jeden Namen: Art bestimmen und Normalform angeben.

Arten:
- person: konkrete Person
- party: politische Partei oder Fraktion (auch „Union“, „Grüne“, „Die Linke“)
- organization: Behörde, Unternehmen, Verband, Verein, Medium, Institution, Parlament
- place: Staat, Region, Stadt, Ort
- event: benanntes Ereignis (Wahl, Gipfel, Krieg)
- role: Funktions- oder Rollenbezeichnung ohne Namen („CDU-Chef“, „US-Präsident“, „Kanzler“)
- other: sonstiger echter Name (Gesetz, Produkt, Volksgruppe)
- noise: kein Name, sondern Satzbruchstück, Allgemeinbegriff oder Erkennungsfehler („Tragendes“, „eigenen Partei“, „Abgeordneten“)

Normalform: übliche deutsche Schreibweise im Nominativ („Deutschen Bundestag“ → „Bundestag“, „Saxony-Anhalt“ → „Sachsen-Anhalt“,
„Netanyahu“ → „Benjamin Netanjahu“, „Siegmunds“ → „Ulrich Siegmund“ nur wenn der Kontext eindeutig ist). Bei Unsicherheit den Namen
unverändert lassen. Keine Wertungen, keine Erklärungen. Jeden übergebenen Namen genau einmal zurückgeben."""


async def candidates(s, days: int = 30, limit: int = 3000) -> list[tuple[str, int, str | None, str]]:
    """Häufige Namen ohne KI-Aufbereitung: (Name, Nennungen, spaCy-Label, Beispielüberschrift)."""
    rows = (await s.execute(text(
        "with c as (select e, count(*) n, (array_agg(a.title order by a.id desc))[1] t from articles a, unnest(a.entities) e "
        "  where a.fetched_at > now() - make_interval(days => :d) and a.state <> 'duplicate' group by e having count(*) >= :m) "
        "select c.e, c.n, en.ner_label, c.t from c left join entity_names en on en.name = c.e "
        "where en.ai_at is null order by c.n desc limit :l"), {"d": days, "m": MIN_MENTIONS, "l": limit})).all()
    return [(r[0], r[1], r[2], r[3] or "") for r in rows]


def batch_prompt(batch: list[tuple[str, int, str | None, str]]) -> str:
    lines = ["Namen (Name | Erkennung | Beispielüberschrift):"]
    for name, _n, label, title in batch:
        lines.append(f"- {name} | {label or '?'} | {title[:110]}")
    return "\n".join(lines)


async def normalize_pending(limit: int = 3000, override_budget: bool = False) -> str:
    """Häufige, noch nicht aufbereitete Namen per KI einordnen. Liefert einen Kurzstatus."""
    from sqlalchemy.dialects.postgresql import insert

    from app.db.models import EntityName, LlmSettings
    from app.db.session import SessionLocal
    from app.llm.client import structured_call

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        if not (cfg and cfg.enabled and cfg.insights_ai):
            return "aus"
        todo = await candidates(s, limit=limit)
        known = {r.lower() for r in (await s.scalars(select(EntityName.name))).all()} | {t[0].lower() for t in todo}
    done, cost, failed = 0, 0.0, 0
    for b in range(0, len(todo), BATCH):
        chunk = todo[b:b + BATCH]
        async with SessionLocal() as s:
            cfg = await s.get(LlmSettings, 1)
            res = await structured_call(
                s, cfg, system=SYSTEM, user=batch_prompt(chunk), schema=EntOut, purpose="entity_normalize", ref_id=None,
                model=MODEL, max_tokens=12000, effort="low", expected_output_tokens=len(chunk) * 22,
                budget_mode="ignore" if override_budget else "auto",
            )
            cost += float(res.cost_eur or 0)
            if res.status != "ok" or not res.parsed:
                failed += 1
                await s.commit()
                if res.status == "blocked":
                    break
                continue
            given = {n for n, *_ in chunk}
            now = datetime.now(UTC)
            rows = {}
            for it in res.parsed.items:
                if it.name not in given or it.kind not in KINDS:
                    continue
                rows[it.name] = {"name": it.name, "canonical": accept_canonical(it.name, it.canonical, known), "kind": it.kind, "ai_at": now}
            if rows:
                stmt = insert(EntityName).values(list(rows.values()))
                await s.execute(stmt.on_conflict_do_update(index_elements=["name"], set_={
                    "canonical": stmt.excluded.canonical, "kind": stmt.excluded.kind, "ai_at": stmt.excluded.ai_at}))
            done += len(rows)
            await s.commit()
    status = f"{done} Namen aufbereitet" + (f", {failed} Blöcke fehlgeschlagen" if failed else "") + (f" · {cost:.3f} €" if cost else "")
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        cfg.insights_ai_last_run_at, cfg.insights_ai_last_status = datetime.now(UTC), status
        await s.commit()
    log.info("entity_normalize: %s", status)
    return status

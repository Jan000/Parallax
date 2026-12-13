"""KI-Beschreibung eines Akteurs-Netzwerks (auf Knopfdruck, mit Kostenangebot, zwischengespeichert).

Je auffälliger Verbindung liest die KI die Sätze, in denen beide Namen gemeinsam vorkommen, und benennt die Beziehung
knapp und neutral; dazu Gruppennamen für die automatisch erkannten Gruppen und eine kurze Lesehilfe. Belege sind
immer Artikel-IDs aus der Datenbank (die KI wählt nur unter den gezeigten Beispielsätzen); die Beschreibungen prüft
anschließend die Belegprüfung (app/verify/evidence.py) gegen die Artikeltexte.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select, text

log = logging.getLogger(__name__)

MODEL = "claude-haiku-5-5"
TOP_EDGES = 60       # so viele Verbindungen werden beschrieben – zuerst die zwischen den wichtigsten Namen
EXAMPLES = 2         # Beispielsätze je Verbindung
CACHE_H = 24
SEP = "␟"


def cache_key(name: str, days: int) -> str:
    return f"rel|{name.strip().lower()}|{days}"[:160]


class RelItem(BaseModel):
    pair: str = Field(description="Paar-ID wie übergeben, z. B. P3")
    label: str = Field(description="Art der Beziehung in höchstens 5 Wörtern, z. B. „Koalitionspartner“, „Kandidat bei“")
    description: str = Field(description="Ein sachlicher Satz, was die Beispielsätze über die Beziehung sagen")
    examples: list[str] = Field(description="IDs der Beispielsätze (E…), die die Beschreibung stützen")


class GroupItem(BaseModel):
    group: int
    title: str = Field(description="Neutraler Kurzname der Gruppe in 1–4 Wörtern, z. B. „Koalitionsrunde“")


class RelOut(BaseModel):
    relations: list[RelItem]
    groups: list[GroupItem]
    summary: str = Field(description="3–4 sachliche Sätze: welche Gruppen es gibt und welche Namen sie verbinden")


SYSTEM = """Du beschreibst ein Netzwerk von Namen, die in Nachrichtenartikeln gemeinsam mit einem Akteur vorkommen.
Grundlage sind ausschließlich die übergebenen Beispielsätze. Regeln:
- Beschreibe jede Beziehung knapp und sachlich, so wie die Sätze sie darstellen. Keine Wertung, keine Vermutungen,
  kein Wissen von außerhalb der Sätze. Geben die Sätze keine klare Beziehung her, schreibe „gemeinsam erwähnt“ und
  beschreibe nur den Zusammenhang, in dem beide vorkommen.
- Nenne bei examples nur IDs von Sätzen, die die Beschreibung wirklich stützen.
- Gruppennamen neutral und beschreibend (Thema oder Ereignis), keine Zuschreibungen.
- Lesehilfe: welche Gruppen es gibt und welche Namen zwischen ihnen vermitteln; nur was die Daten zeigen.
Antworte auf Deutsch."""


def build_prompt(center: str, net: dict, top: int = TOP_EDGES) -> tuple[str, dict[str, tuple[str, str]], dict[str, int]]:
    """Prompt aus dem Netzwerk; liefert (Prompt, Paar-ID → (a, b), Beispiel-ID → Artikel-ID)."""
    inner = [e for e in net["edges"] if e["a"] != center]
    # Reihenfolge: Paare, deren weniger wichtiger Name noch weit oben steht, zuerst (die sieht man in der Grafik
    # zuerst), innerhalb gleicher Wichtigkeit die auffälligsten
    rank = {n["name"]: n.get("rank", 999) for n in net["nodes"]}
    inner.sort(key=lambda e: (max(rank.get(e["a"], 999), rank.get(e["b"], 999)), -e.get("z", 0)))
    pairs, ex_ids = {}, {}
    lines = [f"Akteur: {center}", f"Grundlage: {net['articles']} Artikel, Verbindungen = gemeinsame Nennung im selben Satz.", "", "Gruppen:"]
    groups: dict[int, list[str]] = {}
    for n in net["nodes"]:
        if n.get("community", -1) >= 0:
            groups.setdefault(n["community"], []).append(n["name"])
    for g, members in sorted(groups.items()):
        lines.append(f"G{g}: {', '.join(members[:10])}")
    lines += ["", "Verbindungen mit Beispielsätzen:"]
    k = 0
    for e in inner[:top]:
        exs = net.get("examples", {}).get(f"{e['a']}{SEP}{e['b']}", [])
        if not exs:
            continue
        pid = f"P{len(pairs) + 1}"
        pairs[pid] = (e["a"], e["b"])
        lines.append(f"\n{pid}: {e['a']} – {e['b']} ({e['weight']} gemeinsame Sätze, {e.get('lift', 0):.1f}× häufiger als zufällig)")
        for art_id, sent in exs:
            k += 1
            ex_ids[f"E{k}"] = art_id
            lines.append(f"  E{k}: {sent[:350]}")
    lines.append("\nBeschreibe jede Verbindung (P…) und benenne jede Gruppe (G…).")
    return "\n".join(lines), pairs, ex_ids


async def _network(s, name: str, days: int) -> dict:
    from app.insights.attention import _since, actor_network

    hits = (await s.execute(text(
        "select src.bubble_id, a.entities, a.id, concat_ws(E'\\n', a.title, a.lead, left(a.body_text, 4000)) "
        "from articles a join sources src on src.id = a.source_id "
        "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate' "
        "and (:n = any(a.entities) or a.tsv @@ phraseto_tsquery('simple', :n))"), {"n": name, "since": _since(days)})).all()
    return await actor_network(s, name, hits, 100, examples=EXAMPLES)


async def quote(s, cfg, name: str, days: int) -> dict:
    from app.llm.client import estimate_eur

    net = await _network(s, name, days)
    prompt, pairs, _ = build_prompt(name, net)
    eur = estimate_eur(cfg, MODEL, len(SYSTEM) + len(prompt), output_tokens=len(pairs) * 70 + 500)
    return {"pairs": len(pairs), "quote_eur": float(eur), "model": MODEL}


async def get_cached(s, name: str, days: int) -> dict | None:
    from app.db.models import ActorProfile

    row = await s.get(ActorProfile, cache_key(name, days))
    if row is None:
        return None
    data = dict(row.data)
    # „running“ nach 15 Minuten ohne Ergebnis gilt als abgebrochen
    if data.get("status") == "running" and datetime.now(UTC) - row.built_at > timedelta(minutes=15):
        data["status"], data["detail"] = "error", "abgebrochen"
    data["stale"] = datetime.now(UTC) - row.built_at > timedelta(hours=CACHE_H)
    return data


async def save(s, name: str, days: int, data: dict) -> None:
    from app.db.models import ActorProfile

    key = cache_key(name, days)
    row = await s.get(ActorProfile, key)
    if row:
        row.data, row.built_at = data, datetime.now(UTC)
    else:
        s.add(ActorProfile(key=key, data=data))
    await s.commit()


async def describe(name: str, days: int, override_budget: bool = False) -> dict:
    """Beziehungen benennen, Gruppen benennen, Lesehilfe – danach Belegprüfung der Beschreibungen."""
    from app.db.models import Article, LlmSettings, Source
    from app.db.session import SessionLocal
    from app.llm.client import structured_call
    from app.verify.evidence import verify_result

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        net = await _network(s, name, days)
        prompt, pairs, ex_ids = build_prompt(name, net)
        if not pairs:
            data = {"status": "empty", "detail": "Keine auffälligen Verbindungen mit Beispielsätzen."}
            await save(s, name, days, data)
            return data
        res = await structured_call(
            s, cfg, system=SYSTEM, user=prompt, schema=RelOut, purpose="actor_relations", ref_id=None, model=MODEL,
            max_tokens=16000, effort="low", expected_output_tokens=len(pairs) * 70 + 500,
            budget_mode="ignore" if override_budget else "auto",
        )
        if res.status != "ok" or not res.parsed:
            data = {"status": res.status, "detail": res.detail or "Fehler"}
            await save(s, name, days, data)
            return data
        rels = []
        for it in res.parsed.relations:
            if it.pair not in pairs:
                continue
            ids = sorted({ex_ids[e] for e in it.examples if e in ex_ids})
            a, b = pairs[it.pair]
            rels.append({"a": a, "b": b, "label": it.label.strip()[:60], "description": it.description.strip()[:300], "article_ids": ids})
        groups = {g.group: g.title.strip()[:40] for g in res.parsed.groups}
        # Belegquellen aus der DB (Links nie von der KI)
        all_ids = sorted({i for r in rels for i in r["article_ids"]})
        arts = {}
        if all_ids:
            for aid, title, url, src in (await s.execute(
                select(Article.id, Article.title, Article.url_canonical, Source.name).join(Source, Source.id == Article.source_id)
                .where(Article.id.in_(all_ids)))).all():
                arts[aid] = {"article_id": aid, "title": title, "url": url, "source": src}
        for r in rels:
            r["evidence"] = [arts[i] for i in r["article_ids"] if i in arts]
        # Belegprüfung: jede Beschreibung als Aussage mit ihren Belegartikeln
        pseudo = {"facts": [{"text": f"{r['a']} und {r['b']}: {r['description']}", "article_ids": r["article_ids"]} for r in rels]}
        verification = None
        try:
            v = await verify_result(s, cfg, pseudo, ref_id=0, kind="relations", override_budget=override_budget)
            for r, check in zip(rels, v.get("items", {}).get("facts", [])):
                r["check"] = check
            verification = {k: v.get(k) for k in ("checked_at", "model", "cost_eur", "status", "summary")}
        except Exception:
            log.exception("actor_relations: Belegprüfung fehlgeschlagen")
        data = {
            "status": "ok", "name": name, "days": days, "model": res.model or MODEL, "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "cost_eur": float(res.cost_eur or 0) + float((verification or {}).get("cost_eur") or 0),
            "articles": net["articles"], "units": net.get("units", 0), "summary": res.parsed.summary.strip(),
            "groups": {str(k): v for k, v in groups.items()}, "relations": rels, "verification": verification,
        }
        await save(s, name, days, data)
        return data

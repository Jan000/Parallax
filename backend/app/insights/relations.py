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
TOP_EDGES = 60       # Standard-Stufe – zuerst die Verbindungen zwischen den wichtigsten Namen
CHUNK = 60           # Paare je KI-Aufruf (größere Stufen in mehreren Blöcken)
# Stufen: wie viele Verbindungen (in Reihenfolge der Wichtigkeit) beschrieben werden
LEVELS = {"top": 60, "more": 150, "all": 100_000}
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


class RelOnlyOut(BaseModel):
    """Weitere Blöcke: nur Beziehungen (Gruppen und Lesehilfe stehen schon)."""
    relations: list[RelItem]


SYSTEM = """Du beschreibst ein Netzwerk von Namen, die in Nachrichtenartikeln gemeinsam mit einem Akteur vorkommen.
Grundlage sind ausschließlich die übergebenen Beispielsätze. Regeln:
- Beschreibe jede Beziehung knapp und sachlich, so wie die Sätze sie darstellen. Keine Wertung, keine Vermutungen,
  kein Wissen von außerhalb der Sätze. Geben die Sätze keine klare Beziehung her, schreibe „gemeinsam erwähnt“ und
  beschreibe nur den Zusammenhang, in dem beide vorkommen.
- Nenne bei examples nur IDs von Sätzen, die die Beschreibung wirklich stützen.
- Gruppennamen neutral und beschreibend (Thema oder Ereignis), keine Zuschreibungen.
- Lesehilfe: welche Gruppen es gibt und welche Namen zwischen ihnen vermitteln; nur was die Daten zeigen.
Antworte auf Deutsch."""


def ordered_pairs(center: str, net: dict) -> list[tuple[str, str]]:
    """Alle Verbindungen mit Beispielsätzen, die wichtigsten zuerst: Paare, deren weniger wichtiger Name noch weit
    oben steht (die sieht man in der Grafik zuerst), innerhalb gleicher Wichtigkeit die auffälligsten."""
    rank = {n["name"]: n.get("rank", 999) for n in net["nodes"]}
    inner = [e for e in net["edges"] if e["a"] != center and net.get("examples", {}).get(f"{e['a']}{SEP}{e['b']}")]
    inner.sort(key=lambda e: (max(rank.get(e["a"], 999), rank.get(e["b"], 999)), -e.get("z", 0)))
    return [(e["a"], e["b"]) for e in inner]


def build_prompt(center: str, net: dict, top: int = TOP_EDGES, only: list[tuple[str, str]] | None = None,
                 groups: bool = True) -> tuple[str, dict[str, tuple[str, str]], dict[str, int]]:
    """Prompt aus dem Netzwerk; liefert (Prompt, Paar-ID → (a, b), Beispiel-ID → Artikel-ID).
    [only] = genau diese Paare (Blöcke/Nachbeschreiben), sonst die [top] wichtigsten; [groups] = Gruppen benennen."""
    edges = {(e["a"], e["b"]): e for e in net["edges"] if e["a"] != center}
    chosen = only if only is not None else ordered_pairs(center, net)[:top]
    pairs, ex_ids = {}, {}
    lines = [f"Akteur: {center}", f"Grundlage: {net['articles']} Artikel, Verbindungen = gemeinsame Nennung im selben Satz.", ""]
    if groups:
        lines.append("Gruppen:")
        grp: dict[int, list[str]] = {}
        for n in net["nodes"]:
            if n.get("community", -1) >= 0:
                grp.setdefault(n["community"], []).append(n["name"])
        for g, members in sorted(grp.items()):
            lines.append(f"G{g}: {', '.join(members[:10])}")
        lines.append("")
    lines.append("Verbindungen mit Beispielsätzen:")
    k = 0
    for a, b in chosen:
        e = edges.get((a, b))
        exs = net.get("examples", {}).get(f"{a}{SEP}{b}", [])
        if not e or not exs:
            continue
        pid = f"P{len(pairs) + 1}"
        pairs[pid] = (a, b)
        lines.append(f"\n{pid}: {a} – {b} ({e['weight']} gemeinsame Sätze, {e.get('lift', 0):.1f}× häufiger als zufällig)")
        for art_id, sent in exs:
            k += 1
            ex_ids[f"E{k}"] = art_id
            lines.append(f"  E{k}: {sent[:350]}")
    lines.append("\nBeschreibe jede Verbindung (P…)" + (" und benenne jede Gruppe (G…)." if groups else ". Gruppen und Lesehilfe entfallen."))
    return "\n".join(lines), pairs, ex_ids


def chunks(items: list, size: int = CHUNK) -> list[list]:
    return [items[i:i + size] for i in range(0, len(items), size)]


async def _network(s, name: str, days: int) -> dict:
    from app.insights.attention import _since, actor_network

    hits = (await s.execute(text(
        "select src.bubble_id, a.entities, a.id, concat_ws(E'\\n', a.title, a.lead, left(a.body_text, 4000)) "
        "from articles a join sources src on src.id = a.source_id "
        "where coalesce(a.published_at, a.fetched_at) >= :since and a.state <> 'duplicate' "
        "and (:n = any(a.entities) or a.tsv @@ phraseto_tsquery('simple', :n))"), {"n": name, "since": _since(days)})).all()
    return await actor_network(s, name, hits, 100, examples=EXAMPLES)


VERIFY_SRC_CHARS = 4000  # angenommene Textlänge je Belegartikel für die Schätzung der Belegprüfung
CHARS_PER_TOKEN_SRC = 2.6  # gemessen 12/2026: 200 000 Zeichen Belegtext ≈ 77 000 Tokens


def verify_estimate_eur(cfg, n: int) -> float:
    """Kosten der Belegprüfung für n Beschreibungen, so wie abgerechnet wird: Blöcke à 15 Aussagen; bei mehreren
    Blöcken werden die Belegtexte einmal in den Prompt-Cache geschrieben und danach günstig gelesen."""
    from math import ceil

    from app.llm.pricing import cost_usd, price_for

    price = price_for(cfg.verify_model, cfg.price_overrides)
    if not price or n <= 0:
        return 0.0
    prefix = int(min(200_000, n * EXAMPLES * VERIFY_SRC_CHARS) / CHARS_PER_TOKEN_SRC)
    blocks = ceil(n / 15)
    # je Aufruf rechnen (Langkontext-Tarif gilt pro Anfrage, nicht für die Summe)
    if blocks == 1:
        usd = cost_usd(price, prefix + 1300, 2500)
    else:
        usd = cost_usd(price, 1300, 2500, cache_write=prefix) + (blocks - 1) * cost_usd(price, 1300, 2500, cache_read=prefix)
    return float(usd) * float(cfg.usd_eur_rate)


async def quote(s, cfg, name: str, days: int, cached: dict | None = None) -> dict:
    """Kostenangebot je Stufe – nur für noch nicht beschriebene Paare (bestehende Beschreibungen bleiben)."""
    from math import ceil

    from app.llm.client import estimate_eur

    net = await _network(s, name, days)
    order = ordered_pairs(name, net)
    done = {(r["a"], r["b"]) for r in ((cached or {}).get("relations") or [])}
    has_summary = bool((cached or {}).get("summary"))
    levels = []
    for key, n in LEVELS.items():
        want = order[:n]
        new = [p for p in want if p not in done]
        eur = 0.0
        for i, part in enumerate(chunks(new)):
            first = i == 0 and not has_summary
            prompt, pairs, _ = build_prompt(name, net, only=part, groups=first)
            eur += float(estimate_eur(cfg, MODEL, len(SYSTEM) + len(prompt), output_tokens=len(pairs) * 70 + (500 if first else 100)))
        if new:
            eur += verify_estimate_eur(cfg, len(new))
        levels.append({"key": key, "pairs": len(want), "new": len(new), "quote_eur": round(eur, 4)})
    full = sum(float(estimate_eur(cfg, MODEL, len(SYSTEM) + len(build_prompt(name, net, only=part, groups=i == 0)[0]),
                                  output_tokens=len(part) * 70 + 500)) for i, part in enumerate(chunks(order[:TOP_EDGES])))
    return {"levels": levels, "total_pairs": len(order), "quote_eur": round(full, 4), "model": MODEL}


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


async def _status(s, name: str, days: int, base: dict, **upd) -> None:
    await save(s, name, days, {**base, **upd})


async def describe(name: str, days: int, override_budget: bool = False, level: str = "top", refresh: bool = False) -> dict:
    """Beziehungen der Stufe [level] benennen (nur fehlende, außer [refresh]), beim ersten Block auch Gruppen und
    Lesehilfe – danach Belegprüfung der neuen Beschreibungen. Bestehende Beschreibungen bleiben erhalten."""
    from app.db.models import Article, LlmSettings, Source
    from app.db.session import SessionLocal
    from app.llm.client import structured_call
    from app.verify.evidence import verify_result

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        cached = await get_cached(s, name, days) or {}
        old = {} if refresh else cached
        old_rels = [] if refresh else list(old.get("relations") or [])
        done = {(r["a"], r["b"]) for r in old_rels}
        net = await _network(s, name, days)
        order = ordered_pairs(name, net)
        todo = [p for p in order[:LEVELS.get(level, TOP_EDGES)] if p not in done]
        base = {k: v for k, v in old.items() if k not in ("status", "detail", "stale", "progress")}
        if not todo and old_rels:
            await _status(s, name, days, base, status="ok")
            return base
        if not todo:
            data = {"status": "empty", "detail": "Keine auffälligen Verbindungen mit Beispielsätzen."}
            await save(s, name, days, data)
            return data
        need_summary = refresh or not old.get("summary")
        parts = chunks(todo)
        new_rels, groups, summary, cost, models = [], dict(old.get("groups") or {}), old.get("summary"), 0.0, set()
        for i, part in enumerate(parts):
            first = i == 0 and need_summary
            await _status(s, name, days, {**base, "relations": old_rels + new_rels}, status="running",
                          progress=f"Block {i + 1} von {len(parts)}" if len(parts) > 1 else None)
            prompt, pairs, ex_ids = build_prompt(name, net, only=part, groups=first)
            res = await structured_call(
                s, cfg, system=SYSTEM, user=prompt, schema=RelOut if first else RelOnlyOut, purpose="actor_relations", ref_id=None,
                model=MODEL, max_tokens=16000, effort="low", expected_output_tokens=len(pairs) * 70 + (500 if first else 100),
                budget_mode="ignore" if override_budget else "auto",
            )
            cost += float(res.cost_eur or 0)
            if res.status != "ok" or not res.parsed:
                if not new_rels and not old_rels:
                    data = {"status": res.status, "detail": res.detail or "Fehler"}
                    await save(s, name, days, data)
                    return data
                break  # Teilergebnis behalten
            models.add(res.model or MODEL)
            for it in res.parsed.relations:
                if it.pair not in pairs:
                    continue
                ids = sorted({ex_ids[e] for e in it.examples if e in ex_ids})
                a, b = pairs[it.pair]
                new_rels.append({"a": a, "b": b, "label": it.label.strip()[:60], "description": it.description.strip()[:300], "article_ids": ids})
            if first:
                groups = {str(g.group): g.title.strip()[:40] for g in res.parsed.groups}
                summary = res.parsed.summary.strip()
        # Belegquellen aus der DB (Links nie von der KI)
        all_ids = sorted({i for r in new_rels for i in r["article_ids"]})
        arts = {}
        if all_ids:
            for aid, title, url, src in (await s.execute(
                select(Article.id, Article.title, Article.url_canonical, Source.name).join(Source, Source.id == Article.source_id)
                .where(Article.id.in_(all_ids)))).all():
                arts[aid] = {"article_id": aid, "title": title, "url": url, "source": src}
        for r in new_rels:
            r["evidence"] = [arts[i] for i in r["article_ids"] if i in arts]
        # Belegprüfung der neuen Beschreibungen (jede als Aussage mit ihren Belegartikeln)
        verification = old.get("verification")
        if new_rels:
            await _status(s, name, days, {**base, "relations": old_rels + new_rels}, status="running", progress="Belegprüfung")
            pseudo = {"facts": [{"text": f"{r['a']} und {r['b']}: {r['description']}", "article_ids": r["article_ids"]} for r in new_rels]}
            try:
                v = await verify_result(s, cfg, pseudo, ref_id=0, kind="relations", override_budget=override_budget)
                for r, check in zip(new_rels, v.get("items", {}).get("facts", [])):
                    r["check"] = check
                verification = {k: v.get(k) for k in ("checked_at", "model", "status")}
                cost += float(v.get("cost_eur") or 0)
            except Exception:
                log.exception("actor_relations: Belegprüfung fehlgeschlagen")
        rels = old_rels + new_rels
        complete = [k for k, n in LEVELS.items() if all(p in {(r["a"], r["b"]) for r in rels} for p in order[:n])]
        data = {
            "status": "ok", "name": name, "days": days, "model": ", ".join(sorted(models)) or old.get("model") or MODEL,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "cost_eur": round(float(old.get("cost_eur") or 0) + cost, 6),
            "articles": net["articles"], "units": net.get("units", 0), "summary": summary,
            "groups": groups, "relations": rels, "verification": verification, "levels_done": complete,
            "partial": len(new_rels) < len(todo),
        }
        await save(s, name, days, data)
        return data

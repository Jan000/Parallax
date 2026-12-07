"""Belegprüfung des fertigen Creator-Ergebnisses (Skript-Segmente und Faktenkarten).

Die Analyse ist schon geprüft, aber beim Kürzen und Vereinfachen können Einschränkungen verloren gehen oder Zahlen
verrutschen. Deshalb wird jede Aussage des Skripts und jede Karte erneut gegen ihre Quellen geprüft:
- Quellen, die Artikel in der Datenbank sind → wie bei Analysen gegen den Artikeltext (app/verify/evidence.py),
- übrige Quellen (Webseiten, Primärquellen aus einem Recherche-Gespräch) → gegen das im Gespräch gelesene Material
  (app/verify/claims.py).
Kosten laufen über das Tagesbudget der Belegprüfung (verify_daily_budget_eur).

Ergebnis in result["check"]: {status, checked_at, model, cost_eur, segments: [entry|None], cards: [entry|None], summary}
entry = {verdict, note?, quote?}; None = nicht geprüft (Überleitung ohne Quelle, Karte „unklar“).
"""
from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select

from app.creator.generate import Issue

from app.db.models import ChatMessage, CreatorOutput, LlmSettings
from app.db.session import SessionLocal

log = logging.getLogger(__name__)


def statements(result: dict) -> list[tuple[str, int, dict]]:
    """(Bereich, Index, {text, by?, refs}) aller prüfbaren Aussagen. Generierte Abschnitte ohne Quelle sind Überleitungen
    (nicht geprüft); selbst geschriebene/geänderte Abschnitte (own) ohne Quelle werden gegen das gesamte Material geprüft."""
    out = []
    for i, seg in enumerate(result.get("segments") or []):
        if seg.get("text", "").strip() and (seg.get("refs") or seg.get("own")):
            out.append(("segments", i, {"text": seg["text"], "refs": seg.get("refs") or []}))
    for i, c in enumerate(result.get("cards") or []):
        if c.get("status") == "unklar" or not c.get("refs"):
            continue
        txt = c.get("text", "") + (f" ({c['big']})" if c.get("big") else "")
        if c.get("bars"):
            txt += " – Werte: " + "; ".join(f"{b.get('label')}: {b.get('shown') or b.get('value')}" for b in c["bars"])
        out.append(("cards", i, {"text": txt, "refs": c["refs"], "by": c.get("by") if c.get("status") in ("umstritten", "meinung") else None}))
    from app.creator.storyboard import statement

    for i, b in enumerate((result.get("storyboard") or {}).get("beats") or []):
        txt = statement(b)  # Textaussagen der Storyboard-Bausteine (Zahlen prüft schon storyboard.validate)
        if txt and b.get("refs"):
            out.append(("beats", i, {"text": txt, "refs": b["refs"]}))
    return out


async def backfill_article_ids(s, r: dict) -> bool:
    """Ältere Ergebnisse speichern zu Quellen nur die URL: Artikel-ID über die URL nachtragen (dann ist der Artikeltext
    für die Prüfung verfügbar). → True, wenn etwas ergänzt wurde."""
    from app.db.models import Article

    sources = r.get("sources") or {}
    missing = {v["url"]: k for k, v in sources.items() if v.get("url") and not v.get("article_id")}
    if not missing:
        return False
    rows = (await s.execute(select(Article.id, Article.url_canonical).where(Article.url_canonical.in_(list(missing))))).all()
    if not rows:
        return False
    new = {k: dict(v) for k, v in sources.items()}
    for aid, url in rows:
        new[missing[url]]["article_id"] = aid
    r["sources"] = new
    return True


def split_routes(stmts: list[tuple[str, int, dict]], sources: dict) -> tuple[list, list]:
    """Aussagen mit ausschließlich Artikel-Quellen → Artikelprüfung, übrige → Prüfung gegen Gesprächsmaterial."""
    art, chat = [], []
    for st in stmts:
        ids = [sources.get(r, {}).get("article_id") for r in st[2]["refs"] if r in sources]
        # ohne Quelle → gegen das gesamte Material (zweiter Weg)
        (art if ids and all(ids) else chat).append(st)
    return art, chat


_SID = re.compile(r"^\[(S\d+)\]")


async def material_for(s, r: dict, refs: list[str] | None, stmts: list[str]) -> list[tuple[str, str]]:
    """Quelltexte zu einem Creator-Ergebnis als (Bezeichnung, Text); Bezeichnung beginnt mit „[S3]“, wenn der Text einer
    Quelle der Quellenliste zugeordnet werden kann. refs=None: alle Quellen (für Abschnitte ohne Quelle und zum Neu-Belegen).
    - Quellen, die Artikel in der Datenbank sind → Artikeltext,
    - Gesprächsmaterial der zugrunde liegenden Recherche (Werkzeug-Ergebnisse) → Quelle per URL im Text zugeordnet,
    - übrige Web-Quellen → Seite abrufen (wie in der Belegprüfung des Assistenten)."""
    from app.verify import claims as C
    from app.verify import evidence as E

    sources = r.get("sources") or {}
    sel = [k for k in (refs if refs is not None else sources.keys()) if k in sources]
    out: list[tuple[str, str]] = []
    arts = {sources[k]["article_id"]: k for k in sel if sources[k].get("article_id")}
    if arts:
        texts, _dates = await E._texts(s, set(arts))
        out += [(f"[{arts[aid]}] {name}", txt) for aid, (name, txt) in texts.items()]
    chats = (r.get("basis") or {}).get("chats") or []
    if chats:
        msgs = list((await s.scalars(select(ChatMessage).where(ChatMessage.session_id.in_(chats)).order_by(ChatMessage.id))).all())
        by_url = {sources[k]["url"]: k for k in sel if sources[k].get("url") and not sources[k].get("article_id")}
        covered: set[str] = set()
        for label, txt in C.material(msgs):
            sid = next((k for u, k in by_url.items() if u in txt), None)
            if sid:
                covered.add(sid)
            out.append((f"[{sid}] {label}" if sid else label, txt))
        todo = [u for u, k in by_url.items() if k not in covered]
        out += [(f"[{by_url[u]}] {label}", txt) for u, label, txt in await C.fetch_pages(msgs, todo)]
    return out


NEUTRALITY_SYSTEM = """Du prüfst das Skript eines kurzen Nachrichtenvideos auf Neutralität und Belegbarkeit anhand des Materials.
Liste jede Stelle, die wertet, zuspitzt, Meinung als Tatsache darstellt, eine wichtige Gegenposition weglässt, relative Zeitangaben ohne Datum enthält oder nicht vom Material gedeckt ist – mit konkretem, neutralerem Formulierungsvorschlag, der nur Material verwendet.
Nur deutliche Probleme, höchstens 5, die wichtigsten zuerst; stilistische Kleinigkeiten nicht.
„quote“ ist die wörtliche Stelle aus dem Skript. Ist alles in Ordnung, bleibt die Liste leer. Schreibe auf Deutsch."""


class NeutralityOut(BaseModel):
    issues: list[Issue]


async def neutrality_review(s, cfg, r: dict, ref_id: int) -> tuple[list[dict] | None, float]:
    from app.creator.generate import SHORTEN_MODEL, script_text
    from app.llm.client import structured_call

    cards = "\n".join(f"- Karte ({c.get('status')}): {c.get('text')}" for c in r.get("cards") or [])
    user = (r.get("material") or "") + "\n\nSkript:\n" + script_text(r) + ("\n\nFaktenkarten:\n" + cards if cards else "")
    res = await structured_call(s, cfg, system=NEUTRALITY_SYSTEM, user=user, schema=NeutralityOut, purpose="creator", ref_id=ref_id,
                                model=SHORTEN_MODEL, max_tokens=6000, effort="low", expected_output_tokens=600, budget_mode="ignore")
    if res.status == "ok" and res.parsed:
        return [i.model_dump() for i in res.parsed.issues], float(res.cost_eur or 0)
    return None, float(res.cost_eur or 0)


async def check_output(output_id: int, neutrality: bool = False, override_budget: bool = False, areas: list[str] | None = None) -> dict | None:
    """areas: nur diese Bereiche prüfen (z. B. ["beats"] nach einem neuen Storyboard) und ins vorhandene Ergebnis übernehmen."""
    from app.verify import claims as C
    from app.verify import evidence as E

    async with SessionLocal() as s:
        x = await s.get(CreatorOutput, output_id)
        if x is None or not x.result:
            return None
        cfg = await s.get(LlmSettings, 1)
        r = dict(x.result)
        await backfill_article_ids(s, r)
        sources = r.get("sources") or {}
        stmts = [st for st in statements(r) if not areas or st[0] in areas]
        res: dict = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "model": None, "cost_eur": 0.0,
                     "segments": [None] * len(r.get("segments") or []), "cards": [None] * len(r.get("cards") or []),
                     "beats": [None] * len((r.get("storyboard") or {}).get("beats") or [])}
        statuses: list[str] = []
        if not cfg.verify_enabled:
            res["status"] = "off"
        elif stmts and not override_budget and await E.spent_today(s) >= cfg.verify_daily_budget_eur:
            res["status"] = "budget"
        else:
            art, chat = split_routes(stmts, sources)
            if art:
                fake = {"facts": [], "claims": []}
                where: list[tuple[str, int, str, int]] = []  # (Abschnitt im Prüfformat, Index dort, Bereich, Index im Ergebnis)
                for area, i, st in art:
                    item = {"text": st["text"], "article_ids": [sources[ref]["article_id"] for ref in st["refs"] if ref in sources]}
                    sec = "claims" if st.get("by") else "facts"
                    if st.get("by"):
                        item["by"] = st["by"]
                    where.append((sec, len(fake[sec]), area, i))
                    fake[sec].append(item)
                v = await E.verify_result(s, cfg, fake, x.id, "creator")
                res["model"] = v.get("model")
                res["cost_eur"] += float(v.get("cost_eur") or 0)
                statuses.append(v.get("status") or "ok")
                for sec, j, area, i in where:
                    it = (v.get("items") or {}).get(sec, [])
                    if j < len(it):
                        res[area][i] = _slim(it[j])
            if chat:
                # Quellen aus dem Gespräch/Web und Abschnitte ohne Quelle: gegen das zugeordnete bzw. gesamte Material
                texts = [(st["text"] + (f" (von: {st['by']})" if st.get("by") else "")) for _a, _i, st in chat]
                free = any(not st["refs"] for _a, _i, st in chat)
                refs = None if free else list(dict.fromkeys(ref for _a, _i, st in chat for ref in st["refs"]))
                mat = await material_for(s, r, refs, texts)
                if not mat:
                    for area, i, _st in chat:
                        # Bausteine ohne prüfbares Material: „ungeprüft“ (bleiben im Video), Skript-Aussagen wie bisher „nicht belegt“
                        res[area][i] = {"verdict": "ungeprueft" if area == "beats" else "nicht_belegt", "note": "Kein gelesenes Material zu dieser Quelle"}
                    statuses.append("ok")
                else:
                    from app.llm.client import structured_call

                    user, qmap = C.build_prompt(texts, mat)
                    call = await structured_call(
                        s, cfg, system=C.SYSTEM_PROMPT.replace("Teilaussagen jeweils mit Urteil und Begründung", "Aussagen eines Videoskripts"),
                        user=user, schema=E.VerifyOut, purpose=E.PURPOSE, ref_id=x.id, model=cfg.verify_model, max_tokens=12000,
                        effort="low", expected_output_tokens=90 * len(texts) + 300, budget_mode="ignore",
                    )
                    res["model"] = call.model or res["model"]
                    res["cost_eur"] += float(call.cost_eur or 0)
                    statuses.append(call.status)
                    if call.status == "ok" and call.parsed:
                        for (area, i, st), it in zip(chat, C.apply(texts, call.parsed.checks, qmap, mat), strict=False):
                            res[area][i] = _slim(it)
                            # eigener Abschnitt ohne Quelle: gefundene Quelle übernehmen (erscheint dann in Beschreibung und Skript)
                            m = _SID.match(it.get("source") or "")
                            if area == "segments" and not st["refs"] and m and it.get("verdict") in ("belegt", "teilweise"):
                                segs = [dict(x) for x in r.get("segments") or []]
                                segs[i]["refs"] = [m.group(1)]
                                r["segments"] = segs
                                res[area][i]["source_added"] = m.group(1)
            res["status"] = "ok" if all(st == "ok" for st in statuses) else ("partial" if "ok" in statuses else (statuses[-1] if statuses else "ok"))
        if neutrality and r.get("material"):
            issues, cost = await neutrality_review(s, cfg, r, x.id)
            res["cost_eur"] += cost
            if issues is not None:
                r["neutrality"] = issues
                res["neutrality_checked"] = True
        old = r.get("check") or {}
        if areas and old.get("status") not in (None, "pending"):
            # nur Teilbereiche geprüft: übrige Ergebnisse und Gesamtstatus der letzten vollständigen Prüfung behalten
            res = {**old, **{a: res[a] for a in areas}, "cost_eur": float(old.get("cost_eur") or 0) + res["cost_eur"],
                   f"{areas[0]}_checked_at": res["checked_at"]}
        res["summary"] = summary(res)
        r["check"] = res
        from app.creator.generate import refresh

        x.result = refresh(r)
        await s.commit()
        log.info("creator check %s: %s", output_id, res["summary"])
        return res


def _slim(it: dict) -> dict:
    out = {k: it[k] for k in ("verdict", "note", "quote", "source", "claimed_quote") if it.get(k)}
    if out.get("source"):  # interne Zuordnung „[S3] …“ als Quellen-ID ausgeben
        m = _SID.match(out["source"])
        out["source"] = m.group(1) if m else None
        if not out["source"]:
            out.pop("source")
    if out.get("note"):  # interne Aussage-Nummern (S2) des Prüfprompts sind für Nutzer bedeutungslos
        note = re.sub(r"\[S\d+\]\s*", "", out["note"])  # Quellen-Markierung der Material-Bezeichnungen
        note = re.sub(r"\b(?:[Ww]ie|[Ss]iehe|vgl\.)\s+S\d+\s*[:,;]?\s*", "", note)
        out["note"] = re.sub(r"\bS\d+\b", "eine andere Aussage", note).strip()
    return out


def summary(res: dict) -> dict:
    out: dict[str, int] = {}
    for area in ("segments", "cards", "beats"):
        for it in res.get(area) or []:
            if it:
                out[it["verdict"]] = out.get(it["verdict"], 0) + 1
    out["checked"] = sum(v for k, v in out.items() if k != "checked")
    out["problems"] = out["checked"] - out.get("belegt", 0)
    return out

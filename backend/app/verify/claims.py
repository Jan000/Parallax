"""Belegprüfung für „Behauptung prüfen“ im Recherche-Assistenten.

Nach einer fertigen Prüfantwort (Chat-Kontext kind=claim) wird jede Teilaussage gegen das Material geprüft,
das der Assistent in diesem Gespräch tatsächlich gelesen hat: Werkzeug-Ergebnisse (Artikel, Primärquellen,
Studien, Faktenchecks, gelesene Webseiten) und die wörtlich zitierten Stellen der Websuche.
Wie bei den Analysen muss das Prüfmodell ein wörtliches Zitat liefern, das der Server im Material wiederfindet.
Teilaussagen, die der Assistent selbst als Meinung oder „nicht überprüfbar“ eingeordnet hat, werden nicht geprüft.

Ergebnis an der Antwort (chat_messages.verification), gleiche Struktur wie bei Analysen:
{"checked_at", "model", "cost_eur", "status", "summary", "items": {"teilaussagen": [...]}, "statements": [...]}
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import ChatMessage, ChatSession, LlmSettings
from app.db.session import SessionLocal
from app.verify.evidence import FUZZY_MIN, HEDGE, PURPOSE, VerifyOut, quote_fuzzy, quote_in, spent_today, summarize

log = logging.getLogger(__name__)

SECTION = "teilaussagen"
SOURCE_CHARS = 6000
TOTAL_CHARS = 150_000
MAX_STATEMENTS = 15

SYSTEM_PROMPT = """Du prüfst, ob eine Faktenprüfung sauber belegt ist. Du erhältst das Material, das der Prüfer während seiner Recherche gelesen hat (Q1, Q2, …: Werkzeug-Ergebnisse, gelesene Webseiten, zitierte Stellen aus der Websuche), und seine Teilaussagen jeweils mit Urteil und Begründung (S1, S2, …).

Prüfe jede Teilaussage ausschließlich gegen das Material, nicht gegen dein Wissen: Trägt das Material das Urteil und die Begründung?
- belegt: Das Material stützt Urteil und Begründung im Kern (Zahlen, Namen, Daten stimmen).
- teilweise: Ein Teil ist belegt, ein Teil fehlt im Material oder ist ungenau wiedergegeben.
- nicht_belegt: Das Material enthält dazu nichts – das Urteil beruht offenbar auf Vorwissen.
- widerspricht: Das Material sagt ausdrücklich etwas anderes als die Begründung.

Zu jedem Urteil außer nicht_belegt gibst du die Quellen-ID und eine WÖRTLICH kopierte Textstelle (Zeichen für Zeichen, höchstens 300 Zeichen) an. Kurze Auslassungen markierst du mit „…“. Erfinde nie ein Zitat; findest du keines, ist das Urteil nicht_belegt.
Antworte für jede Teilaussage genau einmal."""

_LINK = re.compile(r"\[([^\]]+)\]\((?:[^()]|\([^)]*\))*\)")
# Nicht geprüft: Meinungen (weder wahr noch falsch) und „nicht überprüfbar“ (dafür kann es kein belegendes Zitat geben)
_SKIP = re.compile(r"[–-]\s*\**\s*(meinung|nicht überprüfbar)\b", re.I)


def plain(t: str) -> str:
    """Markdown-Links → Linktext, Hervorhebungen entfernen."""
    return re.sub(r"\*\*|__", "", _LINK.sub(r"\1", t)).strip()


def teilaussagen(answer: str) -> list[str]:
    """Aufzählungspunkte unter „### Teilaussagen“ (ohne Meinungen und „nicht überprüfbar“)."""
    m = re.search(r"#+\s*Teilaussagen\s*\n(.*?)(?=\n#+\s|\Z)", answer, re.S | re.I)
    if not m:
        return []
    out = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if line.startswith(("- ", "* ")) and not _SKIP.search(line):
            out.append(plain(line[2:]))
    return out[:MAX_STATEMENTS]


def _tool_content(c) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return json.dumps(c, ensure_ascii=False, default=str)


def material(messages: list[ChatMessage]) -> list[tuple[str, str]]:
    """(Bezeichnung, Text) aller gelesenen Inhalte des Gesprächs, in Reihenfolge."""
    from urllib.parse import urlparse

    from app.chat.tools import BY_NAME

    names: dict[str, str] = {}
    out: list[tuple[str, str]] = []
    for m in messages:
        for b in m.content or []:
            t = b.get("type")
            if t == "tool_use":
                name, inp = b.get("name", ""), b.get("input") or {}
                label = BY_NAME[name].label if name in BY_NAME else name
                if inp.get("url"):
                    label += f" ({urlparse(inp['url']).netloc})"
                elif inp.get("query"):
                    label += f" „{str(inp['query'])[:40]}“"
                names[b["id"]] = label
            elif t == "tool_result" and not b.get("is_error"):
                txt = _tool_content(b.get("content"))
                if len(txt) >= 40:
                    out.append((names.get(b.get("tool_use_id"), "Werkzeug"), txt))
            elif t == "text" and m.role == "assistant":
                for c in b.get("citations") or []:
                    if c.get("cited_text"):
                        out.append((f"Web: {c.get('title') or c.get('url') or ''}"[:120], c["cited_text"]))
    return out


# ---------------------------------------------------------------- Webseiten aus der Websuche nachladen
# Die Websuche liefert dem Assistenten Ausschnitte nur verschlüsselt (encrypted_content); lesbar wären nur zitierte Stellen.
# Damit Aussagen mit Web-Links prüfbar sind, werden verlinkte Treffer, die der Assistent nicht selbst mit read_url gelesen hat,
# für die Prüfung abgerufen (öffentliche Adressen, Bot-Sperren werden respektiert – wie read_url).
MAX_WEB_FETCH = 10
_MD_URL = re.compile(r"\]\((https?://[^)\s]+)\)")
_SKIP_HOSTS = ("doi.org",)  # Studien: Abstract/Volltext steht schon in den Werkzeug-Ergebnissen


def links(text: str) -> list[str]:
    """Web-Links (Markdown) einer Antwort bzw. Aussage, in Reihenfolge, ohne Dubletten."""
    return list(dict.fromkeys(_MD_URL.findall(text or "")))


def _web_index(messages: list[ChatMessage]) -> tuple[dict[str, str], set[str], str]:
    """(URL → Titel der Web-Treffer, mit read_url gelesene URLs, alle Werkzeug-Ergebnisse als Text)."""
    hits: dict[str, str] = {}
    read: set[str] = set()
    blob: list[str] = []
    for m in messages:
        for b in m.content or []:
            t = b.get("type")
            if t == "web_search_tool_result" and isinstance(b.get("content"), list):
                for h in b["content"]:
                    if h.get("url"):
                        hits[h["url"]] = h.get("title") or ""
            elif t == "tool_use" and b.get("name") == "read_url":
                read.add(str((b.get("input") or {}).get("url", "")).strip())
            elif t == "tool_result":
                blob.append(_tool_content(b.get("content")))
    return hits, read, "\n".join(blob)


def focus(text: str, stmts: list[str], limit: int = SOURCE_CHARS) -> str:
    """Lange Seiten auf die Absätze kürzen, die Zahlen und Wörter der Aussagen enthalten (Reihenfolge bleibt)."""
    if len(text) <= limit:
        return text
    keys = {w.lower() for st in stmts for w in re.findall(r"\d[\d.,]*|\w{5,}", st)}
    paras = [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    scored = sorted(range(len(paras)), key=lambda i: -sum(1 for w in re.findall(r"\d[\d.,]*|\w{5,}", paras[i].lower()) if w in keys))
    keep, n = set(), 0
    for i in scored:
        if n + len(paras[i]) > limit:
            continue
        keep.add(i)
        n += len(paras[i]) + 1
    return "\n".join(paras[i] for i in sorted(keep))


async def web_pages(messages: list[ChatMessage], urls: list[str], stmts: list[str]) -> list[tuple[str, str]]:
    """Verlinkte Webseiten, die nur aus der Websuche (oder als Link in Werkzeug-Ergebnissen) bekannt sind, abrufen.
    Nur Adressen, die in Werkzeug- oder Suchergebnissen vorkamen – erfundene Links werden nicht abgerufen."""
    import asyncio
    from urllib.parse import urlparse

    from app.research.studies import _fulltext

    hits, read, blob = _web_index(messages)
    todo = [u for u in urls if u not in read and (u in hits or u in blob)
            and not any(urlparse(u).netloc.endswith(h) for h in _SKIP_HOSTS)][:MAX_WEB_FETCH]
    sem = asyncio.Semaphore(4)

    async def one(u: str) -> tuple[str, str] | None:
        async with sem:
            try:
                text, _kind, _data = await asyncio.wait_for(_fulltext(u), 60)
            except Exception as e:  # noqa: BLE001 – nicht abrufbar: Aussage bleibt dann eben unbelegt
                log.info("Belegprüfung: %s nicht abrufbar (%s)", u, type(e).__name__)
                return None
        if not text:
            return None
        host = re.sub(r"^www\.", "", urlparse(u).netloc)
        return (f"Webseite: {hits.get(u) or host} ({host})"[:120], focus(text, stmts))

    return [r for r in await asyncio.gather(*(one(u) for u in todo)) if r]


def build_prompt(stmts: list[str], mat: list[tuple[str, str]]) -> tuple[str, dict[str, int]]:
    per = min(SOURCE_CHARS, max(1000, TOTAL_CHARS // max(1, len(mat))))
    parts = ["Material:"]
    for n, (name, txt) in enumerate(mat, 1):
        parts.append(f"\n[Q{n}] {name}\n{txt[:per]}")
    parts.append("\nTeilaussagen der Prüfung:")
    parts += [f"S{n} {st}" for n, st in enumerate(stmts, 1)]
    return "\n".join(parts), {f"Q{n}": n - 1 for n in range(1, len(mat) + 1)}


def apply(stmts: list[str], checks, qmap: dict[str, int], mat: list[tuple[str, str]]) -> list[dict]:
    by_id = {c.id.strip().upper(): c for c in checks}
    items = []
    for n, _st in enumerate(stmts, 1):
        c = by_id.get(f"S{n}")
        if c is None:
            items.append({"verdict": "nicht_belegt", "note": "nicht geprüft"})
            continue
        verdict = c.verdict
        # interne Material-IDs (Q5) in der Begründung durch die Bezeichnung ersetzen
        note = re.sub(r"\bQ(\d+)\b", lambda m: mat[qmap[m.group(0)]][0] if m.group(0) in qmap else m.group(0), c.note.strip())
        if verdict == "widerspricht" and HEDGE.search(note):
            verdict = "teilweise"
        entry: dict = {"verdict": verdict, "note": note or None}
        if c.verdict != "nicht_belegt":
            idx = qmap.get(c.source.strip().upper())
            cands = ([idx] if idx is not None else []) + [i for i in range(len(mat)) if i != idx]
            hit = next((i for i in cands if quote_in(c.quote, mat[i][1])), None)
            if hit is None and idx is not None and quote_fuzzy(c.quote, mat[idx][1]) >= FUZZY_MIN:
                hit = idx
            if hit is None:
                entry = {"verdict": "zitat_fehlt", "claimed": c.verdict, "claimed_quote": c.quote.strip()[:300],
                         "note": "Das genannte Zitat steht so nicht im gelesenen Material."}
            else:
                entry.update(quote=c.quote.strip()[:300], source=mat[hit][0])
        items.append({k: v for k, v in entry.items() if v is not None})
    return items


async def verify_claim_answer(message_id: int, override_budget: bool = False) -> dict | None:
    """Prüfantwort (Assistenten-Nachricht) gegen das im Gespräch gelesene Material prüfen und ablegen."""
    from app.api.chat import assistant_text
    from app.llm.client import structured_call

    async with SessionLocal() as s:
        msg = await s.get(ChatMessage, message_id)
        if msg is None or msg.role != "assistant":
            return None
        cfg = await s.get(LlmSettings, 1)
        if not cfg.verify_enabled:
            return None
        stmts = teilaussagen(assistant_text(msg.content))
        if not stmts:
            return None
        history = (
            await s.scalars(select(ChatMessage).where(ChatMessage.session_id == msg.session_id, ChatMessage.id <= msg.id).order_by(ChatMessage.id))
        ).all()
        mat = material(list(history))
        mat += await web_pages(list(history), links(assistant_text(msg.content)), stmts)
        out: dict = {"checked_at": datetime.now(UTC).isoformat(timespec="seconds"), "model": None, "cost_eur": 0.0, "statements": stmts}
        if not mat:
            out.update(status="ok", items={SECTION: [{"verdict": "nicht_belegt", "note": "Kein Material gelesen"} for _ in stmts]})
        elif not override_budget and await spent_today(s) >= cfg.verify_daily_budget_eur:
            out.update(status="budget", items={SECTION: []})
        else:
            sess = await s.get(ChatSession, msg.session_id)
            user, qmap = build_prompt(stmts, mat)
            res = await structured_call(
                s, cfg, system=SYSTEM_PROMPT, user=user, schema=VerifyOut, purpose=PURPOSE, ref_id=sess.id if sess else None,
                model=cfg.verify_model, max_tokens=12000, effort="low", expected_output_tokens=90 * len(stmts) + 300, budget_mode="ignore",
            )
            out.update(model=res.model, cost_eur=float(res.cost_eur or 0), status=res.status)
            if res.status == "ok" and res.parsed:
                out["items"] = {SECTION: apply(stmts, res.parsed.checks, qmap, mat)}
            else:
                out.update(items={SECTION: []}, detail=res.detail)
        out["summary"] = summarize(out["items"], [])
        msg.verification = out
        await s.commit()
        log.info("claim verification msg %s: %s", message_id, out.get("summary"))
        return out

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
Zahlen können verschieden geschrieben sein (7.846 = 7 846 = 7846; 69,2 % = 69.2 %); Tabellen im Material sind oft als Zeilen mit „|“ wiedergegeben.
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


_WORD = re.compile(r"\d[\d.,]*\d|\d|\w{5,}")
_THOUSANDS = re.compile(r"(?<=\d)[\s.'\u00a0\u202f](?=\d{3}(?!\d))")


def _tokens(t: str) -> set[str]:
    """Zahlen und längere Wörter, Tausendertrennzeichen vereinheitlicht (7.846 = 7 846 = 7846)."""
    return set(_WORD.findall(_THOUSANDS.sub("", t.lower())))


def _pieces(text: str, size: int = 600) -> list[str]:
    """Text in Abschnitte zerlegen: Zeilen (auch maskierte \\n in JSON-Ergebnissen), lange Zeilen satzweise in Fenster."""
    out: list[str] = []
    for line in re.split(r"\n|\\n", text):
        line = line.strip()
        if not line:
            continue
        if len(line) <= size:
            out.append(line)
            continue
        cur = ""
        for sent in re.split(r"(?<=[.!?;])\s+|(?<=\",)\s*", line):
            if cur and len(cur) + len(sent) > size:
                out.append(cur)
                cur = ""
            cur = (cur + " " + sent).strip() if cur else sent
            while len(cur) > size * 2:  # Satz ohne Satzzeichen
                out.append(cur[:size])
                cur = cur[size:]
        if cur:
            out.append(cur)
    return out


def focus(text: str, stmts: list[str], limit: int = SOURCE_CHARS) -> str:
    """Lange Quellen auf den Kopf (Titel/Herkunft) und die Abschnitte kürzen, die Zahlen und Wörter der Aussagen enthalten.
    Reihenfolge bleibt; Lücken werden mit „…“ markiert. Zitate prüft der Server weiterhin gegen den vollen Text."""
    if len(text) <= limit:
        return text
    keys = set().union(*(_tokens(st) for st in stmts)) if stmts else set()
    paras = _pieces(text)
    score = [sum(2 if w[0].isdigit() else 1 for w in _tokens(p) if w in keys) for p in paras]
    keep, n = set(), 0
    for i in [0, *sorted(range(len(paras)), key=lambda i: -score[i])]:  # Kopf immer, dann nach Treffern
        if i in keep or (i and score[i] == 0) or n + len(paras[i]) + 2 > limit:
            continue
        keep.add(i)
        n += len(paras[i]) + 2
    out, last = [], -1
    for i in sorted(keep):
        if last >= 0 and i != last + 1:
            out.append("…")
        out.append(paras[i])
        last = i
    return "\n".join(out)[:limit]


async def web_pages(messages: list[ChatMessage], urls: list[str], stmts: list[str]) -> list[tuple[str, str]]:
    """(Bezeichnung, Text) nachgeladener Webseiten, s. fetch_pages."""
    return [(label, text) for _u, label, text in await fetch_pages(messages, urls)]


async def fetch_pages(messages: list[ChatMessage], urls: list[str]) -> list[tuple[str, str, str]]:
    """(URL, Bezeichnung, Text): Verlinkte Webseiten, die nur aus der Websuche (oder als Link in Werkzeug-Ergebnissen) bekannt sind, abrufen.
    Nur Adressen, die in Werkzeug- oder Suchergebnissen vorkamen – erfundene Links werden nicht abgerufen."""
    import asyncio
    from urllib.parse import urlparse

    from app.research.studies import _fulltext

    hits, read, blob = _web_index(messages)
    todo = [u for u in urls if u not in read and (u in hits or u in blob)
            and not any(urlparse(u).netloc.endswith(h) for h in _SKIP_HOSTS)][:MAX_WEB_FETCH]
    sem = asyncio.Semaphore(4)

    async def one(u: str) -> tuple[str, str, str] | None:
        async with sem:
            try:
                text, _kind, _data = await asyncio.wait_for(_fulltext(u), 60)
            except Exception as e:  # noqa: BLE001 – nicht abrufbar: Aussage bleibt dann eben unbelegt
                log.info("Belegprüfung: %s nicht abrufbar (%s)", u, type(e).__name__)
                return None
        if not text:
            return None
        host = re.sub(r"^www\.", "", urlparse(u).netloc)
        # voller Text (gedeckelt): build_prompt wählt die passenden Stellen, Zitate werden gegen den ganzen Text geprüft
        return (u, f"Webseite: {hits.get(u) or host} ({host})"[:120], text[:80_000])

    return [r for r in await asyncio.gather(*(one(u) for u in todo)) if r]


def build_prompt(stmts: list[str], mat: list[tuple[str, str]]) -> tuple[str, dict[str, int]]:
    per = min(SOURCE_CHARS, max(1000, TOTAL_CHARS // max(1, len(mat))))
    parts = ["Material:"]
    for n, (name, txt) in enumerate(mat, 1):
        parts.append(f"\n[Q{n}] {name}\n{focus(txt, stmts, per)}")  # passende Stellen statt nur des Anfangs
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

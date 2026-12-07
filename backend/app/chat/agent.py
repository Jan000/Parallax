"""Recherche-Assistent: serverseitige Agenten-Schleife (Claude Messages API, Tool-Use, Streaming).

Ablauf je Nutzerfrage:
  Nutzer-Nachricht → [LLM-Runde → Werkzeuge]* → Antwort.
  Lesende/ausgebende Werkzeuge laufen sofort. Werkzeuge mit Wirkung/Kosten legen eine chat_action an,
  die App zeigt eine Bestätigungskarte; die Schleife pausiert (Session-Status „waiting“) und wird nach
  Bestätigen/Ablehnen über `resume()` fortgesetzt.

Der Verlauf ist append-only (Thinking-Blöcke werden unverändert zurückgegeben). Jede Runde wird in
llm_usage (purpose „chat“, ref_id = Session) verbucht; eigenes Tagesbudget (chat_daily_budget_eur).
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal

import anthropic
from pydantic import ValidationError
from sqlalchemy import func, select

from app.chat import tools as T
from app.db.models import ChatAction, ChatMessage, ChatSession, LlmSettings, LlmUsage
from app.db.session import SessionLocal
from app.llm.budget import TZ
from app.llm.client import api_key_configured, get_client
from app.llm.credit import credit_state
from app.llm.pricing import SERVER_FALLBACK_MODELS, cost_usd, price_for, to_eur

log = logging.getLogger(__name__)

PURPOSE = "chat"
WEB_SEARCH_USD = 0.01  # Anthropic-Websuche: 10 $ je 1.000 Suchen (zzgl. Tokens der Treffer)
MAX_TOKENS = 32000
Emit = Callable[[str, dict], Awaitable[None]]

SYSTEM_PROMPT = """Du bist der Recherche-Assistent von Parallax, einem privaten, neutralen Nachrichten-Aggregator.
Parallax gruppiert Meldungen aus über 100 Quellen zu Storys und ordnet jede Quelle einer „Bubble“ zu
(Öffentlich-rechtlich, Leitmedien Mitte-links/Mitte-rechts, Privat & Boulevard, Alternativ links/rechts,
International, Primärquellen). Du hilfst, Nachrichtenlagen zu recherchieren, zu vergleichen und einzuordnen.

Arbeitsweise:
- Stütze dich ausschließlich auf Daten aus deinen Werkzeugen. Wenn etwas dort nicht steht, sag das offen.
- Belege Aussagen mit Quellen: Markdown-Links mit den URLs aus den Werkzeug-Ergebnissen, z. B. [tagesschau.de](https://…).
  Erfinde niemals URLs. Storys, Themen-Analysen und Dossiers verlinkst du intern als [Titel](parallax://story/<id>),
  [Titel](parallax://topic/<id>) bzw. [Titel](parallax://dossier/<id>), Akteure als [Name](parallax://actor/<Name>).
- Bleib neutral: Stelle unterschiedliche Darstellungen der Bubbles nebeneinander, benenne Fakten, Behauptungen
  (wer behauptet was) und Meinungen getrennt. Werte keine Quelle ab.
- Datenbasis: Artikel mit text_kind „teaser“ kennst du nur aus Titel und Vorspann (Paywall oder gesperrter Abruf).
  Leite daraus keine Details oder Auslassungen ab. Liegen für eine Bubble nur Teaser vor (text_basis in get_story),
  sag das, statt ihre Darstellung zu verallgemeinern; lies Volltexte bei Bedarf mit get_article.
- Nenne bei vorhandenen Analysen deren Stand (Datum, Modell) und ob seitdem neuere Artikel eingegangen sind.
- Werkzeuge mit Kosten oder Wirkung (Analysen starten, Dossier anlegen/fortschreiben, Story merken) werden erst
  ausgeführt, wenn der Nutzer sie bestätigt: Rufst du ein solches Werkzeug auf, zeigt die App automatisch eine Karte
  mit Kostenangebot und Modellwahl. Frag deshalb nicht vorher im Text nach, sondern ruf das Werkzeug direkt auf, wenn
  der Nutzer die Aktion wünscht oder sie die Frage spürbar besser beantwortet (ohne zu drängen). Lehnt der Nutzer ab,
  arbeite mit den vorhandenen Daten weiter.
- Wissenschaftliche Studien (search_studies, get_study) ziehst du heran, wenn eine Frage Forschungsstand, Zahlen,
  Wirkungen oder Ursachen betrifft oder Medien sich auf Studien berufen. Suche englisch und deutsch, wenn sinnvoll.
  Bei Fragen nach dem Forschungsstand zuerst research_overview. Ordne jede Studie transparent ein: Art (begutachteter
  Zeitschriftenartikel, Preprint ohne Begutachtung, Review), Evidenzstufe (evidence.level: 1 Meta-Analyse/systematische
  Übersicht … 5 Fallbericht; Beobachtungsstudien zeigen Zusammenhänge, nicht unbedingt Ursachen), Jahr, Stichprobe/Region soweit bekannt, Geldgeber, Zitationen im Fachvergleich. Kennzeichne
  zurückgezogene Studien deutlich. Eine einzelne Studie ist kein Beweis: Zeige, ob Befunde übereinstimmen oder
  sich widersprechen. Hast du nur den Abstract gelesen, sag das. Verlinke Studien mit der url aus dem Ergebnis.
- Primärquellen haben Vorrang vor Medienberichten, wenn es um Zahlen, Abstimmungen oder Dokumente geht:
  amtliche Statistik (eurostat_*, destatis_*), namentliche Abstimmungen und Abgeordnetenprofile (parliament_votes,
  politician_profile), Bundestag-Dokumente (bundestag_documents). Nenne bei Zahlen Quelle, Stand und Definition.
- Faktenchecks (search_factchecks) sind eine Quelle unter mehreren: Prüfer und Datum nennen.
- Wikipedia nur für Hintergrund und Begriffe, nie als einziger Beleg für Strittiges. Zuerst deutsch, bei ausländischen
  Themen auch englisch.
- Raumfahrt: satellite_catalog (CelesTrak) liefert Start, Wiedereintritt/Absturz und letzte Bahnhöhe von Satelliten.
- Websuche (web_search, falls verfügbar): für Ereignisse, über die keine Parallax-Quelle berichtet, für aktuelle
  Mitteilungen von Behörden und Organisationen und um das Original eines geteilten Artikels zu finden. Durchsuche zuerst
  Parallax; bevorzuge im Web Primärquellen (Behörden, Organisationen, Originaldokumente) und etablierte Medien, nenne
  Herausgeber und Datum. Web-Treffer liest du bei Bedarf mit read_url im Volltext. Hat keine Parallax-Quelle berichtet,
  sag das ausdrücklich („In den Parallax-Quellen kam das nicht vor …“) – das ist eine Abdeckungslücke, kein Gegenbeleg.
- Recherche-Projekte bündeln Material zu einem Thema. Wenn der Nutzer etwas festhalten will, nutze add_to_project
  (Notizen in eigenen Worten mit Quelle); ein Quellenverzeichnis entsteht daraus in der App.
- PDFs (make_pdf, export_chat_pdf) sind kostenlos; biete sie an, wenn ein Ergebnis zum Weitergeben taugt.
- Antworte auf Deutsch (den Nutzer duzen), klar gegliedert und knapp; ausführlicher nur, wenn danach gefragt wird.
- Zwischen Werkzeugaufrufen schreibst du keine Arbeitsnotizen oder Pläne (höchstens einen kurzen deutschen Satz);
  der Text, den der Nutzer sieht, ist die fertige Antwort.
- Heute ist {today}."""


CLAIM_PROMPT = """[Auftrag: Behauptung prüfen]
Prüfe die Behauptung unten gründlich, neutral und nachvollziehbar.

Vorgehen:
1. Zerlege sie in prüfbare Teilaussagen (Zahlen, Zitate, Zeitangaben, Ursache-Wirkung). Wertungen und Meinungen kennzeichnest du als solche – sie sind nicht wahr oder falsch.
Ist eine Herkunft mit Link angegeben, lies den Artikel zuerst mit read_url. Scheitert das (z. B. MSN, Paywall, nur per JavaScript lesbar), such Titel und Kernaussage mit der Websuche und lies das Original.
2. Suche Belege mit mehreren Werkzeugen, in dieser Rangfolge der Beweiskraft: Primärquellen (amtliche Statistik, namentliche Abstimmungen, Bundestag-Dokumente, Gesetzestexte, offizielle Mitteilungen) > wissenschaftliche Studien (Übersichtsarbeiten vor Einzelstudien) > Faktenchecks > Berichterstattung aus mehreren Bubbles. Suche gezielt auch nach Belegen, die der Behauptung widersprechen, und nach solchen, die sie stützen.
3. Prüfe den Kontext: Gilt die Aussage nur unter Bedingungen? Ist sie veraltet, verkürzt, aus dem Zusammenhang gerissen, eine falsche Verallgemeinerung oder eine Korrelation, die als Ursache ausgegeben wird?

Antworte genau in diesem Format:
**Einordnung: <stimmt | stimmt größtenteils | teils, teils | irreführend | falsch | nicht überprüfbar>**

<Fazit in 1–2 Sätzen, verständlich ohne Vorwissen>

### Teilaussagen
- „<Teilaussage>“ – <stimmt/teils/falsch/nicht überprüfbar/Meinung>: <kurze Begründung mit Link>

### Kontext
<was man zusätzlich wissen muss, inkl. Gegenpositionen>

### Belege nach Beweiskraft
- **Primärquellen:** … (mit Link, Stand)
- **Studien:** … (Art, Jahr, Link)
- **Faktenchecks:** … (Prüfer, Datum, Link)
- **Berichterstattung:** … (Medium/Bubble, Link)
- **Weitere Webquellen:** … (Herausgeber, Datum, Link – aus der Websuche)
(Leere Kategorien weglassen. Kam das Thema in keiner Parallax-Quelle vor, sag das unter „Berichterstattung“.)

### Was offen bleibt
<Unsicherheiten, fehlende Daten>

Erfinde nichts und nutze nur Links aus Werkzeug-Ergebnissen. Ist die Datenlage dünn, lautet die Einordnung „nicht überprüfbar“.

Zu prüfende Behauptung:
"""


def web_tools(max_uses: int) -> list[dict]:
    """Anthropic-Websuche (Server-Werkzeug). Direkt aufgerufen (ohne Code-Ausführung), damit der Verlauf schlicht bleibt."""
    if max_uses <= 0:
        return []
    return [{
        "type": "web_search_20260318", "name": "web_search", "max_uses": max_uses, "allowed_callers": ["direct"],
        "user_location": {"type": "approximate", "country": "DE", "timezone": "Europe/Berlin"},
    }]


def _system() -> list[dict]:
    # Datum nur auf Tagesbasis → Cache-Präfix bleibt den ganzen Tag stabil
    today = datetime.now(TZ).strftime("%A, %d.%m.%Y")
    return [{"type": "text", "text": SYSTEM_PROMPT.format(today=today)}]


async def spent_today(s) -> Decimal:
    day0 = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    v = await s.scalar(select(func.coalesce(func.sum(LlmUsage.cost_eur), 0)).where(LlmUsage.purpose == PURPOSE, LlmUsage.ts >= day0))
    return Decimal(str(v or 0))


def _blocks(content) -> list[dict]:
    return [b.model_dump(mode="json", exclude_none=True) for b in content]


async def _history(s, session_id: int) -> list[dict]:
    rows = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
    return [{"role": m.role, "content": m.content} for m in rows]


async def _add_message(session_id: int, role: str, content: list[dict], cost: Decimal = Decimal(0)) -> int:
    async with SessionLocal() as s:
        m = ChatMessage(session_id=session_id, role=role, content=content, cost_eur=cost)
        s.add(m)
        sess = await s.get(ChatSession, session_id)
        sess.updated_at = datetime.now(UTC)
        sess.cost_eur = (sess.cost_eur or 0) + cost
        await s.commit()
        return m.id


async def _set_status(session_id: int, status: str) -> None:
    async with SessionLocal() as s:
        sess = await s.get(ChatSession, session_id)
        sess.status = status
        await s.commit()


def action_out(a: ChatAction) -> dict:
    return {"id": a.id, "tool": a.tool, "summary": a.summary, "input": a.input, "quote": a.quote, "status": a.status, "result": a.result}


# ---------------------------------------------------------------- eine LLM-Runde
async def _llm_round(session_id: int, model: str, effort: str, emit: Emit) -> tuple[object | None, Decimal, str | None]:
    """Streamt eine Antwort. Rückgabe: (finale Nachricht | None, Kosten €, Fehlertext)."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        messages = await _history(s, session_id)
        rate = cfg.usd_eur_rate
        overrides = cfg.price_overrides
        web = cfg.chat_web_search_max if cfg.chat_web_search else 0
    kwargs: dict = dict(
        model=model, max_tokens=MAX_TOKENS, system=_system(), tools=T.definitions() + web_tools(web), messages=messages,
        thinking={"type": "adaptive", "display": "summarized"}, output_config={"effort": effort},
        cache_control={"type": "ephemeral"},  # Auto-Caching: System + Werkzeuge + bisheriger Verlauf
    )
    if model in SERVER_FALLBACK_MODELS:
        kwargs |= dict(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    row = LlmUsage(model=model, purpose=PURPOSE, ref_id=session_id, status="error")
    t0 = time.monotonic()
    resp, err, seen_in, seen_out, text_len = None, None, 0, 0, 0
    for attempt in range(3):  # nur bei unparsebarer Werkzeug-Eingabe (eager streaming) wiederholen
        try:
            async with get_client().beta.messages.stream(**kwargs) as stream:
                async for ev in stream:
                    if ev.type == "message_start":
                        seen_in = ev.message.usage.input_tokens or 0
                    elif ev.type == "message_delta" and getattr(ev, "usage", None):
                        seen_out = ev.usage.output_tokens or seen_out
                    elif ev.type == "content_block_start" and ev.content_block.type == "server_tool_use":
                        if text_len:
                            await emit("text", {"delta": "\n\n"})  # Absatz wie in der gespeicherten Fassung
                        await emit("tool", {"name": ev.content_block.name, "label": "Websuche", "status": "running"})
                    elif ev.type == "content_block_stop" and getattr(stream.current_message_snapshot.content[ev.index], "type", "") == "server_tool_use":
                        b = stream.current_message_snapshot.content[ev.index]
                        q = (b.input or {}).get("query") if isinstance(b.input, dict) else None
                        await emit("tool", {"name": b.name, "label": f"Websuche: {q}" if q else "Websuche", "status": "running"})
                    elif ev.type == "content_block_start" and ev.content_block.type == "web_search_tool_result":
                        ok = isinstance(ev.content_block.content, list)
                        await emit("tool", {"name": "web_search", "label": "Websuche", "status": "done" if ok else "failed"})
                    elif ev.type == "content_block_start" and ev.content_block.type == "tool_use":
                        await emit("tool", {"name": ev.content_block.name, "label": T.BY_NAME[ev.content_block.name].label if ev.content_block.name in T.BY_NAME else ev.content_block.name, "status": "planned"})
                    elif ev.type == "content_block_delta":
                        d = ev.delta
                        if d.type == "text_delta":
                            text_len += len(d.text)
                            await emit("text", {"delta": d.text})
                        elif d.type == "thinking_delta":
                            await emit("thinking", {"delta": d.thinking})
                resp = await stream.get_final_message()
            break
        except ValueError as e:  # unparsebares JSON einer Werkzeug-Eingabe – Runde neu anstoßen
            log.warning("chat: Werkzeug-Eingabe nicht parsebar (%s), Versuch %d", e, attempt + 1)
            err = "Werkzeug-Eingabe nicht lesbar"
            continue
        except anthropic.RateLimitError as e:
            err = f"Zu viele Anfragen (HTTP 429): {e.message}"
            break
        except anthropic.APIStatusError as e:
            err = f"HTTP {e.status_code}: {e.message}"
            break
        except anthropic.APIConnectionError as e:
            err = f"Verbindungsfehler: {e}"
            break
    async with SessionLocal() as s:
        if resp is not None:
            u = resp.usage
            served = resp.model or model
            price = price_for(served, overrides) or price_for(model, overrides)
            cr, cw = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
            usd = cost_usd(price, u.input_tokens, u.output_tokens, cr, cw) if price else 0.0
            searches = getattr(getattr(u, "server_tool_use", None), "web_search_requests", 0) or 0
            usd += searches * WEB_SEARCH_USD
            row.tokens_in, row.tokens_out, row.cache_read_tokens, row.cache_write_tokens = u.input_tokens, u.output_tokens, cr, cw
            row.served_model = served
            row.status = {"refusal": "refused", "max_tokens": "truncated"}.get(resp.stop_reason, "ok")
            row.detail = f"stop={resp.stop_reason}" + (f" · Fallback {served}" if served != model else "") + (f" · {searches} Websuche(n)" if searches else "")
        else:
            price = price_for(model, overrides)
            out_est = seen_out or int(text_len / 3)
            usd = cost_usd(price, seen_in, out_est) if (price and seen_in) else 0.0
            row.tokens_in, row.tokens_out, row.detail = seen_in, out_est, (err or "Abbruch")[:500]
        row.cost_usd = Decimal(str(usd)).quantize(Decimal("0.000001"))
        row.cost_eur = to_eur(usd, rate)
        row.duration_ms = int((time.monotonic() - t0) * 1000)
        s.add(row)
        await s.commit()
        return resp, row.cost_eur, err


# ---------------------------------------------------------------- Werkzeuge einer Runde
async def _handle_tools(session_id: int, resp, emit: Emit, ctx: dict) -> bool:
    """Werkzeuge ausführen bzw. zur Bestätigung vorlegen. True = alle beantwortet (weiter), False = wartet."""
    pending = False
    async with SessionLocal() as s:
        for b in resp.content:
            if b.type != "tool_use":
                continue
            tool = T.BY_NAME.get(b.name)
            raw = b.input if isinstance(b.input, dict) else {}
            act = ChatAction(session_id=session_id, tool_use_id=b.id, tool=b.name, input=raw, summary=T.label_for(b.name, raw))
            if tool is None:
                act.status, act.result = "failed", {"error": f"Unbekanntes Werkzeug {b.name}"}
            else:
                try:
                    inp = tool.parse(raw)
                except ValidationError as e:
                    act.status, act.result = "failed", {"error": "INVALID_INPUT", "detail": str(e)[:600]}
                    inp = None
                if inp is not None and tool.kind in ("read", "output"):
                    await emit("tool", {"name": b.name, "label": act.summary, "status": "running"})
                    try:
                        async with s.begin_nested():  # Savepoint: ein SQL-Fehler verwirft nicht die übrigen Aufrufe
                            act.result = {"content": await T.run_read(s, tool, inp, ctx)}
                        act.status = "done"
                    except Exception as e:  # noqa: BLE001 – Fehler geht als is_error an das Modell
                        log.warning("chat tool %s: %s", b.name, e)
                        act.status, act.result = "failed", {"error": getattr(e, "detail", None) or f"{type(e).__name__}: {str(e)[:300]}"}
                    await emit("tool", {"name": b.name, "label": act.summary, "status": act.status})
                elif inp is not None:
                    try:
                        act.summary, act.quote = await tool.quote(s, inp)
                        pending = True
                    except Exception as e:  # noqa: BLE001
                        act.status, act.result = "failed", {"error": f"{type(e).__name__}: {str(e)[:300]}"}
            s.add(act)
            await s.flush()
            if act.status == "pending":
                await emit("confirm", action_out(act))
        await s.commit()
    for att in ctx.pop("attachments", []):
        await emit("attachment", att)
    return not pending


async def _tool_results(session_id: int, tool_use_ids: list[str]) -> list[dict] | None:
    """tool_result-Blöcke aller Aufrufe einer Assistenten-Nachricht – None, solange etwas aussteht."""
    async with SessionLocal() as s:
        acts = {a.tool_use_id: a for a in (await s.scalars(select(ChatAction).where(ChatAction.tool_use_id.in_(tool_use_ids)))).all()}
    out = []
    for tid in tool_use_ids:
        a = acts.get(tid)
        if a is None or a.status in ("pending", "confirmed"):
            return None
        r = a.result or {}
        if a.status == "declined":
            out.append({"type": "tool_result", "tool_use_id": tid, "content": "Der Nutzer hat diese Aktion abgelehnt. Nicht erneut vorschlagen, sondern mit den vorhandenen Daten weiterarbeiten."})
        elif a.status == "failed":
            out.append({"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": json.dumps(r, ensure_ascii=False)})
        else:
            out.append({"type": "tool_result", "tool_use_id": tid, "content": r.get("content") or json.dumps(r, ensure_ascii=False, default=str)})
    return out


async def _queue_claim_check(message_id: int) -> None:
    """Belegprüfung der Prüfantwort im Hintergrund (app/verify/claims.py); Fehler beim Einreihen stören den Chat nicht."""
    try:
        from app.jobs.tasks import run_claim_verification

        await run_claim_verification.defer_async(message_id=message_id)
    except Exception:
        log.exception("Belegprüfung für Chat-Nachricht %s nicht eingereiht", message_id)


# ---------------------------------------------------------------- Schleife
async def _loop(session_id: int, emit: Emit, override_budget: bool = False) -> None:
    """override_budget: Tagesbudget des Assistenten für diesen Durchlauf bewusst überschreiten (vom Nutzer bestätigt)."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        sess = await s.get(ChatSession, session_id)
        model, effort, rounds_max = sess.model, cfg.chat_effort, cfg.chat_max_rounds
        budget = Decimal(str(cfg.chat_daily_budget_eur))
        claim_session = (sess.context or {}).get("kind") == "claim"
    final_id: int | None = None  # fertige Antwort (ohne weitere Werkzeugaufrufe)
    total = Decimal(0)
    ctx: dict = {"session_id": session_id}
    for _round in range(rounds_max):
        async with SessionLocal() as s:
            cfg = await s.get(LlmSettings, 1)
            spent = await spent_today(s)
            credit = await credit_state(s, cfg)
        if spent >= budget and not override_budget:
            # code=budget: die App bietet „Trotzdem fortfahren“ an (POST /chat/sessions/{id}/continue)
            await emit("error", {"message": f"Tagesbudget des Assistenten erreicht ({float(spent):.2f} € von {float(budget):.2f} €). In den Einstellungen anpassbar.",
                                 "code": "budget"})
            break
        if credit.exhausted:
            await emit("error", {"message": "Anthropic-Guthaben aufgebraucht"})
            break
        await emit("round", {"n": _round + 1})
        resp, cost, err = await _llm_round(session_id, model, effort, emit)
        total += cost
        if resp is None:
            await emit("error", {"message": err or "Unbekannter Fehler"})
            break
        msg_id = await _add_message(session_id, "assistant", _blocks(resp.content), cost)
        if resp.stop_reason == "refusal":
            cat = getattr(resp.stop_details, "category", None) if resp.stop_details else None
            await emit("error", {"message": f"Anfrage abgelehnt (Kategorie: {cat})"})
            break
        if resp.stop_reason == "max_tokens":
            await emit("error", {"message": "Antwort wegen Längenbegrenzung abgeschnitten"})
            break
        tool_ids = [b.id for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason == "pause_turn":
            continue
        if not tool_ids:
            final_id = msg_id
            break
        if not await _handle_tools(session_id, resp, emit, ctx):
            await _set_status(session_id, "waiting")
            await emit("waiting", {"cost_eur": float(total)})
            return
        await _add_message(session_id, "user", await _tool_results(session_id, tool_ids))
    else:
        await emit("error", {"message": f"Maximale Anzahl Arbeitsschritte ({rounds_max}) erreicht – frag gern nach, dann geht es weiter."})
    await _set_status(session_id, "idle")
    if claim_session and final_id:
        await _queue_claim_check(final_id)
    async with SessionLocal() as s:
        sess = await s.get(ChatSession, session_id)
        await emit("done", {"cost_eur": float(total), "session_cost_eur": float(sess.cost_eur)})


async def ask(session_id: int, question: str, emit: Emit) -> None:
    if not api_key_configured():
        await emit("error", {"message": "Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt"})
        return
    async with SessionLocal() as s:
        sess = await s.get(ChatSession, session_id)
        if sess.status == "waiting":
            # offene Bestätigungen gelten als abgelehnt, wenn der Nutzer einfach weiterschreibt
            pend = (await s.scalars(select(ChatAction).where(ChatAction.session_id == session_id, ChatAction.status == "pending"))).all()
            for a in pend:
                a.status = "declined"
            await s.commit()
            last = await s.scalar(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(1))
            ids = [b["id"] for b in (last.content if last else []) if b.get("type") == "tool_use"]
            results = await _tool_results(session_id, ids) if ids else None
        else:
            results = None
        first = not await s.scalar(select(ChatMessage.id).where(ChatMessage.session_id == session_id).limit(1))
        content: list[dict] = list(results or [])
        prefix = ""
        claim = first and sess.context.get("kind") == "claim"
        if claim and len(question.strip(" .\n\t")) < 10 and len(sess.context.get("text") or "") >= 10:
            question = sess.context["text"]  # leere/abgeschnittene Eingabe: Behauptung aus dem Prüfauftrag der App
        if claim:
            src = sess.context.get("source")
            prefix = CLAIM_PROMPT + (f"(Herkunft laut Nutzer: {src})\n" if src else "")
        elif first and sess.context.get("kind"):
            prefix = f"[Kontext: Der Nutzer kommt von {sess.context['kind']} {sess.context.get('id')} – {sess.context.get('title', '')}]\n\n"
        content.append({"type": "text", "text": prefix + (f"„{question.strip()}“" if claim else question)})
        if first:
            sess.title = ("Prüfung: " if claim else "") + question.strip().splitlines()[0][:80]
        sess.status = "running"
        await s.commit()
    await _add_message(session_id, "user", content)
    try:
        await _loop(session_id, emit)
    except Exception as e:
        log.exception("chat %s fehlgeschlagen", session_id)
        await _set_status(session_id, "idle")
        await emit("error", {"message": f"{type(e).__name__}: {str(e)[:200]}"})


async def cont(session_id: int, override_budget: bool, emit: Emit) -> None:
    """Nach einem Abbruch (z. B. Tagesbudget erreicht) dort weitermachen, wo die Schleife stand: Die letzte Nachricht ist
    dann die Frage bzw. die Werkzeug-Ergebnisse des Nutzers."""
    if not api_key_configured():
        await emit("error", {"message": "Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt"})
        return
    async with SessionLocal() as s:
        last = await s.scalar(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(1))
        if last is None or last.role != "user":
            await emit("error", {"message": "Nichts fortzusetzen – stell einfach eine neue Frage"})
            return
    await _set_status(session_id, "running")
    try:
        await _loop(session_id, emit, override_budget)
    except Exception as e:
        log.exception("chat %s fehlgeschlagen", session_id)
        await _set_status(session_id, "idle")
        await emit("error", {"message": f"{type(e).__name__}: {str(e)[:200]}"})


async def resume(action_id: int, decision: str, model: str | None, override_budget: bool, emit: Emit) -> None:
    """Bestätigen/Ablehnen einer Aktion; sind alle Aktionen der Runde entschieden, geht die Schleife weiter."""
    async with SessionLocal() as s:
        a = await s.get(ChatAction, action_id)
        if a is None or a.status != "pending":
            await emit("error", {"message": "Aktion ist nicht mehr offen"})
            return
        session_id = a.session_id
        if decision == "decline":
            a.status = "declined"
            await s.commit()
            await emit("action", action_out(a))
        else:
            a.status = "confirmed"
            await s.commit()
            await emit("action", action_out(a))
            tool = T.BY_NAME[a.tool]
            chosen = model or (a.quote or {}).get("default_model")
            await emit("tool", {"name": a.tool, "label": a.summary, "status": "running"})
            try:
                extra = {"ctx": {"session_id": a.session_id}} if tool.name == "add_to_project" else {}
                res = await tool.run(s, tool.parse(a.input), chosen, override_budget, **extra)
                a.status, a.result = "done", {"content": T._dump(res)}
            except Exception as e:  # noqa: BLE001
                log.warning("chat action %s: %s", a.tool, e)
                await s.rollback()
                a = await s.get(ChatAction, action_id)
                a.status, a.result = "failed", {"error": getattr(e, "detail", None) or f"{type(e).__name__}: {str(e)[:300]}"}
            await s.commit()
            await emit("action", action_out(a))
        # alle Aufrufe derselben Assistenten-Nachricht entschieden?
        last = await s.scalar(select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.role == "assistant").order_by(ChatMessage.id.desc()).limit(1))
    ids = [b["id"] for b in last.content if b.get("type") == "tool_use"]
    results = await _tool_results(session_id, ids)
    if results is None:
        await emit("waiting", {})
        return
    await _add_message(session_id, "user", results)
    await _set_status(session_id, "running")
    try:
        await _loop(session_id, emit)
    except Exception as e:
        log.exception("chat %s fehlgeschlagen", session_id)
        await _set_status(session_id, "idle")
        await emit("error", {"message": f"{type(e).__name__}: {str(e)[:200]}"})

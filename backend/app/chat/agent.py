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

import re

import anthropic
from pydantic import BaseModel, ValidationError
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
  Herausgeber und Datum. Die Websuche liefert nur Ausschnitte: Zahlen, Zitate und Kernaussagen aus Web-Treffern liest du
  vor dem Zitieren mit read_url im Volltext nach (sonst lassen sie sich später nicht belegen). Web-Quellen außerhalb von
  Parallax ordnest du keiner Bubble zu – Bubbles gibt es nur für Parallax-Quellen. Nenne stattdessen Herausgeber und,
  soweit bekannt, die Trägerschaft (z. B. staatlich, Partei, Verband, Unternehmen). Ein Web-Treffer belegt, was dort
  verbreitet wird; als Beleg für Tatsachen stützt du dich zusätzlich auf Primärquellen oder unabhängige Quellen. Hat keine Parallax-Quelle berichtet,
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


# ---------------------------------------------------------------- Recherchetiefe
# effort: Denktiefe je Runde; web/rounds: Faktor auf die Einstellungen; reviews: Anzahl kritischer Durchsichten mit Nachrecherche
DEPTHS: dict[str, dict] = {
    "schnell": {"label": "schnell", "effort": "medium", "web": 0.6, "rounds": 0.6, "reviews": 0},
    "gruendlich": {"label": "gründlich", "effort": "high", "web": 1.0, "rounds": 1.0, "reviews": 1},
    "tief": {"label": "tief", "effort": "high", "web": 2.0, "rounds": 1.5, "reviews": 2},
}
DEPTH_MARK = "[Recherchetiefe:"
REVIEW_MARK = "[Nachrecherche]"

_DEPTH_GUIDE = {
    "schnell": "Beantworte zügig mit wenigen, gezielten Werkzeugaufrufen. Sag offen, was du dabei nicht geprüft hast.",
    "gruendlich": (
        "Lies die zentralen Belege selbst, statt dich auf Suchtreffer zu verlassen: Zahlen, Zitate und Kernaussagen aus der "
        "Websuche mit read_url im Volltext nachlesen; Studien, auf die sich das Ergebnis stützt, mit get_study (Volltext, "
        "Effektgrößen, Stichprobe). Amtliche Zahlen möglichst direkt aus der Tabelle (destatis_table, eurostat_data) statt aus "
        "Medienberichten. Bevor du antwortest: Was ist noch offen und mit deinen Werkzeugen klärbar? Das klärst du zuerst. "
        "Unter „Was offen bleibt“ steht nur, was sich wirklich nicht klären ließ – jeweils mit Grund."
    ),
}
_DEPTH_GUIDE["tief"] = _DEPTH_GUIDE["gruendlich"] + (
    " Zusätzlich: Stütze jede Kernaussage auf mindestens zwei unabhängige Quellen, lies die 3–5 wichtigsten Quellen im "
    "Volltext, suche aktiv nach Gegenbelegen und alternativen Erklärungen und prüfe sie, statt sie nur zu erwähnen. "
    "Ausführlichkeit ist hier erwünscht."
)


def depth_of(sess_depth: str | None, cfg_depth: str | None) -> str:
    for d in (sess_depth, cfg_depth):
        if d in DEPTHS:
            return d
    return "gruendlich"


def depth_block(depth: str) -> dict:
    """Anweisung zur Recherchetiefe als eigener Textblock vor der Frage (render() zeigt nur den letzten Textblock)."""
    return {"type": "text", "text": f"{DEPTH_MARK} {DEPTHS[depth]['label']}]\n{_DEPTH_GUIDE[depth]}"}


REVIEW_SYSTEM = """Du bist kritische Redaktion eines Recherche-Assistenten. Du erhältst eine Nutzerfrage, die Liste der bereits
genutzten Werkzeuge und die fertige Antwort. Finde Lücken, die sich mit den verfügbaren Werkzeugen JETZT noch schließen lassen:
- Zahlen, Zitate oder Kernaussagen, die nur auf Suchtreffern/Medienberichten beruhen, obwohl das Original (Webseite per read_url,
  amtliche Tabelle, Studie im Volltext) abrufbar wäre;
- Aussagen, die ausdrücklich ungeprüft sind („nur Abstract gelesen“, „nicht gefunden“, „nicht geprüft“, „Details habe ich nicht“);
- Punkte unter „Was offen bleibt“, die mit einem Werkzeug klärbar sind;
- fehlende Gegenpositionen oder alternative Erklärungen, die die Antwort nur erwähnt, aber nicht prüft;
- Widersprüche innerhalb der Antwort oder Schlüsse, die über die Belege hinausgehen.
Nicht aufnehmen: Lücken, die grundsätzlich nicht zu schließen sind (Daten existieren nicht, Paywall/Bot-Sperre bereits gemeldet),
Stil- und Formatfragen, bloße Wünsche nach mehr Ausführlichkeit.
Höchstens {n} Punkte, die wichtigsten zuerst. „point“: was offen/schwach ist (ein Satz). „action“: konkreter nächster Schritt mit
Werkzeug und Suchbegriff/URL/Tabellencode, soweit bekannt. Ist die Antwort gut belegt, bleibt die Liste leer. Schreibe auf Deutsch."""

REVIEW_TOOLS = (
    "Verfügbare Werkzeuge: search_articles/get_article/get_story (Parallax-Quellen), read_url (Webseite/PDF im Volltext), "
    "web_search, research_overview/search_studies/get_study (Studien, Volltext bei Open Access), destatis_search/destatis_table, "
    "eurostat_search/eurostat_data, parliament_votes, politician_profile, bundestag_documents, search_factchecks, wikipedia, "
    "satellite_catalog."
)


class ReviewGap(BaseModel):
    point: str
    action: str


class ReviewOut(BaseModel):
    gaps: list[ReviewGap]


def review_message(gaps: list[ReviewGap]) -> str:
    lines = [REVIEW_MARK, "Kritische Durchsicht deiner Antwort – diese Punkte lassen sich mit deinen Werkzeugen noch klären:"]
    lines += [f"{i}. {g.point} → {g.action}" for i, g in enumerate(gaps, 1)]
    lines.append(
        "Recherchiere sie jetzt nach. Gib danach die vollständige, überarbeitete Antwort im selben Format aus – sie ersetzt die "
        "bisherige, verweise also nicht auf sie. Was sich trotz Nachrecherche nicht klären lässt, steht mit Grund unter „Was offen bleibt“."
    )
    return "\n".join(lines)


def review_points(text: str) -> list[str]:
    """Punkte aus einer gespeicherten Nachrecherche-Nachricht (für die Anzeige)."""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^\d+\.\s+(.*?)(?:\s+→\s+.*)?$", ln.strip())
        if m:
            out.append(m.group(1))
    return out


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


def sanitize(messages: list[dict]) -> list[dict]:
    """Verlauf für die API gültig machen: Werkzeugaufrufe ohne Ergebnis entfernen (z. B. abgebrochene Websuche:
    `server_tool_use` ohne `web_search_tool_result`), sonst lehnt die API jede weitere Runde der Sitzung ab.
    Ergebnisse ohne zugehörigen Aufruf fallen ebenfalls weg; leere Nachrichten werden ausgelassen."""
    out: list[dict] = []
    open_ids: set[str] = set()  # Werkzeugaufrufe der vorigen Assistenten-Nachricht, die ein tool_result erwarten
    for i, m in enumerate(messages):
        content = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": str(m["content"])}]
        if m["role"] == "assistant":
            srv = {b.get("tool_use_id") for b in content if b.get("type", "").endswith("_tool_result")}
            nxt = messages[i + 1] if i + 1 < len(messages) and messages[i + 1]["role"] == "user" else None
            nxt_ids = {b.get("tool_use_id") for b in (nxt["content"] if nxt and isinstance(nxt["content"], list) else []) if b.get("type") == "tool_result"}
            last = i == len(messages) - 1
            keep = [
                b for b in content
                if not (b.get("type") == "server_tool_use" and b.get("id") not in srv)
                and not (b.get("type") == "tool_use" and not last and b.get("id") not in nxt_ids)
            ]
            open_ids = {b.get("id") for b in keep if b.get("type") == "tool_use"}
            if not any(b.get("type") not in ("thinking", "redacted_thinking") for b in keep):
                open_ids = set()
                continue
            out.append({"role": "assistant", "content": keep})
        else:
            keep = [b for b in content if b.get("type") != "tool_result" or b.get("tool_use_id") in open_ids]
            open_ids = set()
            if keep:
                out.append({"role": m["role"], "content": keep})
    return out


async def _history(s, session_id: int) -> list[dict]:
    rows = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
    return sanitize([{"role": m.role, "content": m.content} for m in rows])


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
async def _llm_round(session_id: int, model: str, effort: str, emit: Emit, web_factor: float = 1.0) -> tuple[object | None, Decimal, str | None]:
    """Streamt eine Antwort. Rückgabe: (finale Nachricht | None, Kosten €, Fehlertext)."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        messages = await _history(s, session_id)
        rate = cfg.usd_eur_rate
        overrides = cfg.price_overrides
        web = max(1, round(cfg.chat_web_search_max * web_factor)) if cfg.chat_web_search and cfg.chat_web_search_max > 0 else 0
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


async def _review(session_id: int, model: str, n: int) -> tuple[list[ReviewGap], Decimal]:
    """Kritische Durchsicht der letzten Antwort: Welche Lücken lassen sich mit den Werkzeugen noch schließen?"""
    from app.api.chat import assistant_text
    from app.llm.client import structured_call

    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        rows = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
        # Beginn der aktuellen Frage: letzte Nutzer-Nachricht mit eigenem Text (keine Werkzeug-Ergebnisse, keine Nachrecherche)
        start = 0
        for i, m in enumerate(rows):
            texts = [b.get("text", "") for b in m.content if b.get("type") == "text"]
            if m.role == "user" and texts and not texts[-1].startswith(REVIEW_MARK):
                start = i
        question = [b.get("text", "") for b in rows[start].content if b.get("type") == "text"][-1] if rows else ""
        used = []
        for m in rows[start:]:
            for b in m.content:
                if b.get("type") in ("tool_use", "server_tool_use"):
                    used.append(T.label_for(b["name"], b.get("input") or {}) if b.get("name") in T.BY_NAME else f"Websuche: {(b.get('input') or {}).get('query', '')}")
        answer = assistant_text(rows[-1].content) if rows else ""
        if len(answer) < 200:
            return [], Decimal(0)
        user = (f"Frage:\n{question[-6000:]}\n\nGenutzte Werkzeuge:\n" + "\n".join(f"- {u}" for u in used[-60:])
                + f"\n\n{REVIEW_TOOLS}\n\nAntwort:\n{answer[-20000:]}")
        res = await structured_call(
            s, cfg, system=REVIEW_SYSTEM.format(n=n), user=user, schema=ReviewOut, purpose=PURPOSE, ref_id=session_id, model=model,
            max_tokens=8000, effort="low", expected_output_tokens=500, budget_mode="ignore",
        )
        cost = Decimal(str(res.cost_eur or 0))
        if res.status != "ok" or not res.parsed:
            log.warning("chat %s: kritische Durchsicht fehlgeschlagen (%s)", session_id, res.status)
            return [], cost
        return [g for g in res.parsed.gaps if g.point.strip()][:n], cost


# ---------------------------------------------------------------- Schleife
async def _loop(session_id: int, emit: Emit, override_budget: bool = False) -> None:
    """override_budget: Tagesbudget des Assistenten für diesen Durchlauf bewusst überschreiten (vom Nutzer bestätigt)."""
    async with SessionLocal() as s:
        cfg = await s.get(LlmSettings, 1)
        sess = await s.get(ChatSession, session_id)
        depth = DEPTHS[depth_of(sess.depth, cfg.chat_depth)]
        model, effort = sess.model, depth["effort"]
        rounds_max = max(4, min(40, round(cfg.chat_max_rounds * depth["rounds"])))
        budget = Decimal(str(cfg.chat_daily_budget_eur))
        claim_session = (sess.context or {}).get("kind") == "claim"
        # Nachrecherchen zählen je Frage: bereits erfolgte seit der letzten echten Nutzerfrage abziehen (z. B. nach Bestätigung)
        rows = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.role == "user").order_by(ChatMessage.id))).all()
        done_reviews = 0
        for m in rows:
            texts = [b.get("text", "") for b in m.content if b.get("type") == "text"]
            if texts and texts[-1].startswith(REVIEW_MARK):
                done_reviews += 1
            elif texts:
                done_reviews = 0
        reviews_left = max(0, depth["reviews"] - done_reviews)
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
        resp, cost, err = await _llm_round(session_id, model, effort, emit, depth["web"])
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
            if reviews_left > 0 and _round < rounds_max - 2:
                reviews_left -= 1
                await emit("tool", {"name": "review", "label": "Kritische Durchsicht", "status": "running"})
                gaps, rcost = await _review(session_id, model, 5 if depth["reviews"] > 1 else 4)
                total += rcost
                await emit("tool", {"name": "review", "label": f"Kritische Durchsicht: {len(gaps)} offene Punkte" if gaps else "Kritische Durchsicht: keine klärbaren Lücken",
                                    "status": "done"})
                if gaps:
                    await _add_message(session_id, "user", [{"type": "text", "text": review_message(gaps)}], rcost)
                    await emit("review", {"points": [g.point for g in gaps]})
                    continue
                if rcost:
                    async with SessionLocal() as s:
                        sess = await s.get(ChatSession, session_id)
                        sess.cost_eur = (sess.cost_eur or 0) + rcost
                        await s.commit()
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


async def ask(session_id: int, question: str, emit: Emit, depth: str = "") -> None:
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
        if depth in DEPTHS:
            sess.depth = depth
        cfg = await s.get(LlmSettings, 1)
        content.append(depth_block(depth_of(sess.depth, cfg.chat_depth)))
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

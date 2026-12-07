"""Recherche-Assistent: Sitzungen, Nachrichten (SSE-Streaming), Bestätigungen, PDF-Protokoll, Einstellungen."""

import asyncio
import json
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatAction, ChatMessage, ChatSession, LlmSettings
from app.db.session import get_session

router = APIRouter(tags=["chat"])
_running: set[asyncio.Task] = set()  # Hintergrund-Läufe festhalten (laufen weiter, auch wenn die App die Verbindung trennt)


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else float(v) if isinstance(v, Decimal) else str(v)


def _sse(run) -> "EventSourceResponse":  # noqa: F821
    """Agentenlauf als Task starten und dessen Ereignisse als Server-Sent Events weiterreichen."""
    from sse_starlette.sse import EventSourceResponse

    q: asyncio.Queue = asyncio.Queue()

    async def emit(event: str, data: dict) -> None:
        await q.put((event, data))

    async def worker():
        try:
            await run(emit)
        finally:
            await q.put(None)

    task = asyncio.create_task(worker())
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def events():
        while True:
            item = await q.get()
            if item is None:
                break
            ev, data = item
            yield {"event": ev, "data": json.dumps(data, default=_iso, ensure_ascii=False)}

    return EventSourceResponse(events(), ping=15)


# ---------------------------------------------------------------- Sitzungen
class SessionIn(BaseModel):
    model: str | None = None
    context: dict = Field(default_factory=dict)  # {"kind": "story"|"topic"|"dossier"|"group", "id": 1, "title": "…"}


def _session_out(x: ChatSession) -> dict:
    return {"id": x.id, "title": x.title, "model": x.model, "context": x.context, "cost_eur": float(x.cost_eur or 0), "status": x.status,
            "depth": x.depth or "", "created_at": x.created_at, "updated_at": x.updated_at}


@router.get("/chat/sessions")
async def list_sessions(s: AsyncSession = Depends(get_session)):
    rows = (await s.scalars(select(ChatSession).order_by(ChatSession.updated_at.desc()).limit(100))).all()
    return [_session_out(x) for x in rows]


@router.post("/chat/sessions", status_code=201)
async def create_session(body: SessionIn, s: AsyncSession = Depends(get_session)):
    from app.llm.pricing import DEFAULT_PRICES

    cfg = await s.get(LlmSettings, 1)
    if not cfg.chat_enabled:
        raise HTTPException(409, "Der Recherche-Assistent ist in den Einstellungen ausgeschaltet")
    model = body.model or cfg.chat_model
    if model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    x = ChatSession(model=model, context=body.context)
    s.add(x)
    await s.commit()
    await s.refresh(x)
    return _session_out(x)


def assistant_text(blocks: list[dict]) -> str:
    """Textblöcke einer Antwort zusammensetzen. Mit Websuche ist der Text an jeder Quellenangabe in Blöcke geteilt:
    direkt aufeinanderfolgende Blöcke ohne Trenner verbinden, nach Werkzeugaufrufen einen Absatz setzen."""
    out, gap = "", False
    for b in blocks:
        if b.get("type") == "text":
            t = b.get("text", "")
            if t:
                out += ("\n\n" if gap and out else "") + t
                gap = False
        elif b.get("type") != "thinking":
            gap = True
    return out.strip()


def verification_out(v: dict) -> dict:
    """Belegprüfung einer Prüfantwort für die App: Zählung und auffällige Teilaussagen."""
    stmts = v.get("statements") or []
    items = (v.get("items") or {}).get("teilaussagen") or []
    problems = [
        {"statement": stmts[i] if i < len(stmts) else "", "verdict": it.get("verdict"), "note": it.get("note")}
        for i, it in enumerate(items) if it.get("verdict") != "belegt"
    ]
    summ = v.get("summary") or {}
    return {"status": v.get("status"), "checked": len(items), "belegt": summ.get("belegt", 0), "problems": problems,
            "cost_eur": v.get("cost_eur") or 0.0}


def render(messages: list[ChatMessage], actions: list[ChatAction]) -> list[dict]:
    """Gespeicherte API-Blöcke → Anzeige-Elemente (Nutzertext, Antworttext, Werkzeug-Chips, Bestätigungskarten, Anhänge)."""
    from app.chat.agent import REVIEW_MARK, action_out, review_points
    from app.chat.tools import BY_NAME

    by_tool = {a.tool_use_id: a for a in actions}
    # Websuche-Ergebnisse können erst in der Folgenachricht stehen (Suche zusammen mit eigenem Werkzeug aufgerufen)
    web_ok = {b.get("tool_use_id"): isinstance(b.get("content"), list) for m in messages for b in m.content if b.get("type") == "web_search_tool_result"}
    items: list[dict] = []
    reviewed: int | None = None  # Index des Antwort-Entwurfs vor der letzten Nachrecherche
    for m in messages:
        texts = [b.get("text", "") for b in m.content if b.get("type") == "text"]
        if m.role == "user" and texts and texts[-1].startswith(REVIEW_MARK):
            # kritische Durchsicht: als Arbeitsschritt des Assistenten anzeigen, der Entwurf davor wird ersetzt
            reviewed = next((i for i in range(len(items) - 1, -1, -1) if items[i]["role"] == "assistant" and items[i]["text"]), None)
            items.append({"id": m.id, "role": "assistant", "text": "", "actions": [], "attachments": [], "cost_eur": float(m.cost_eur or 0),
                          "created_at": m.created_at, "tools": [{"label": f"Nachrecherche: {p}", "status": "done"} for p in review_points(texts[-1])]})
            continue
        if m.role == "user":
            if texts:
                reviewed = None  # neue Frage (Werkzeug-Ergebnisse haben keinen Text)
                t = texts[-1]
                if t.startswith("[Kontext:"):
                    t = t.split("]\n\n", 1)[-1]
                elif t.startswith("[Auftrag: Behauptung prüfen]"):
                    t = t.split("Zu prüfende Behauptung:\n", 1)[-1]  # internen Prüfauftrag nicht anzeigen
                items.append({"id": m.id, "role": "user", "text": t, "created_at": m.created_at})
            continue
        tools, cards, atts = [], [], []
        for b in m.content:
            if b.get("type") == "server_tool_use" and b.get("name") == "web_search":
                q = (b.get("input") or {}).get("query")
                tools.append({"label": f"Websuche: {q}" if q else "Websuche", "status": {True: "done", False: "failed"}.get(web_ok.get(b.get("id")), "done")})
                continue
            if b.get("type") != "tool_use":
                continue
            a = by_tool.get(b["id"])
            kind = BY_NAME[b["name"]].kind if b["name"] in BY_NAME else "read"
            if a is None:
                continue
            if kind == "action":
                cards.append(action_out(a))
            else:
                tools.append({"label": a.summary, "status": a.status})
                if kind == "output" and a.status == "done":
                    try:
                        path = json.loads((a.result or {}).get("content", "{}")).get("attachment")
                    except json.JSONDecodeError:
                        path = None
                    if path:
                        atts.append({"type": "pdf", "title": "Gesprächsprotokoll (PDF)" if "/chat/" in path else "PDF", "path": path})
        text = assistant_text(m.content)
        if text and reviewed is not None:
            # überarbeitete Antwort liegt vor: Entwurf ausblenden (bleibt im Verlauf für das Modell erhalten)
            items[reviewed]["text"] = ""
            items[reviewed]["tools"] = items[reviewed]["tools"] + [{"label": "Entwurf nach kritischer Durchsicht überarbeitet", "status": "done"}]
            items[reviewed].pop("verification", None)
            reviewed = None
        items.append({"id": m.id, "role": "assistant", "text": text, "tools": tools, "actions": cards,
                      "attachments": atts, "cost_eur": float(m.cost_eur or 0), "created_at": m.created_at,
                      **({"verification": verification_out(m.verification)} if m.verification else {})})
    return items


@router.get("/chat/sessions/{session_id}")
async def get_session_detail(session_id: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(ChatSession, session_id)
    if x is None:
        raise HTTPException(404)
    msgs = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
    acts = (await s.scalars(select(ChatAction).where(ChatAction.session_id == session_id))).all()
    return {**_session_out(x), "items": render(list(msgs), list(acts))}


@router.delete("/chat/sessions/{session_id}", status_code=204)
async def delete_session(session_id: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(ChatSession, session_id)
    if x:
        await s.delete(x)
        await s.commit()


class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    depth: Literal["", "schnell", "gruendlich", "tief"] = ""  # "" = zuletzt im Gespräch gewählt bzw. Standard


@router.post("/chat/sessions/{session_id}/messages")
async def ask(session_id: int, body: AskIn, s: AsyncSession = Depends(get_session)):
    from app.chat import agent

    x = await s.get(ChatSession, session_id)
    if x is None:
        raise HTTPException(404)
    if x.status == "running":
        raise HTTPException(409, "Der Assistent arbeitet noch an der letzten Frage")
    return _sse(lambda emit: agent.ask(session_id, body.text.strip(), emit, body.depth))


class ContinueIn(BaseModel):
    override_budget: bool = False


@router.post("/chat/sessions/{session_id}/continue")
async def cont(session_id: int, body: ContinueIn, s: AsyncSession = Depends(get_session)):
    """Abgebrochene Antwort fortsetzen, z. B. nach „Tagesbudget erreicht“ mit override_budget (vom Nutzer bestätigt)."""
    from app.chat import agent

    x = await s.get(ChatSession, session_id)
    if x is None:
        raise HTTPException(404)
    if x.status == "running":
        raise HTTPException(409, "Der Assistent arbeitet noch an der letzten Frage")
    return _sse(lambda emit: agent.cont(session_id, body.override_budget, emit))


@router.post("/chat/messages/{message_id}/verify", status_code=202)
async def verify_message(message_id: int, override_budget: bool = False, s: AsyncSession = Depends(get_session)):
    """Belegprüfung einer Antwort im Modus „Behauptung prüfen“ (erneut) anstoßen, auf Wunsch über das Tagesbudget der Prüfung."""
    from app.jobs.tasks import run_claim_verification

    m = await s.get(ChatMessage, message_id)
    if m is None or m.role != "assistant":
        raise HTTPException(404)
    await run_claim_verification.defer_async(message_id=message_id, override_budget=override_budget)
    return {"queued": True}


class DecisionIn(BaseModel):
    decision: Literal["confirm", "decline"]
    model: str | None = None
    override_budget: bool = False


@router.post("/chat/actions/{action_id}")
async def decide(action_id: int, body: DecisionIn, s: AsyncSession = Depends(get_session)):
    from app.chat import agent

    a = await s.get(ChatAction, action_id)
    if a is None:
        raise HTTPException(404)
    if a.status != "pending":
        raise HTTPException(409, "Aktion ist nicht mehr offen")
    return _sse(lambda emit: agent.resume(action_id, body.decision, body.model or None, body.override_budget, emit))


@router.get("/chat/sessions/{session_id}/export.pdf")
async def export_pdf(session_id: int, s: AsyncSession = Depends(get_session)):
    from app.export.pdf import chat_pdf

    x = await s.get(ChatSession, session_id)
    if x is None:
        raise HTTPException(404)
    msgs = (await s.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id))).all()
    acts = (await s.scalars(select(ChatAction).where(ChatAction.session_id == session_id))).all()
    data = await asyncio.to_thread(chat_pdf, _session_out(x), render(list(msgs), list(acts)))
    name = f"Parallax_Recherche_{session_id}.pdf"
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- Einstellungen
class ChatSettings(BaseModel):
    enabled: bool
    model: str
    effort: Literal["low", "medium", "high"]
    daily_budget_eur: float = Field(ge=0, le=20)
    max_rounds: int = Field(ge=2, le=20)
    web_search: bool = True
    web_search_max: int = Field(default=5, ge=0, le=20)
    depth: Literal["", "schnell", "gruendlich", "tief"] = ""  # Standard-Recherchetiefe ("" = unverändert)


async def _chat_settings(s: AsyncSession, cfg: LlmSettings) -> dict:
    from app.chat.agent import spent_today

    return {"enabled": cfg.chat_enabled, "model": cfg.chat_model, "effort": cfg.chat_effort, "daily_budget_eur": float(cfg.chat_daily_budget_eur),
            "max_rounds": cfg.chat_max_rounds,
            "web_search": cfg.chat_web_search, "web_search_max": cfg.chat_web_search_max, "depth": cfg.chat_depth, "spent_today_eur": float(await spent_today(s))}


@router.get("/settings/chat")
async def get_chat_settings(s: AsyncSession = Depends(get_session)):
    return await _chat_settings(s, await s.get(LlmSettings, 1))


@router.put("/settings/chat")
async def put_chat_settings(body: ChatSettings, s: AsyncSession = Depends(get_session)):
    from app.llm.pricing import DEFAULT_PRICES

    if body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    cfg = await s.get(LlmSettings, 1)
    cfg.chat_enabled, cfg.chat_model, cfg.chat_effort = body.enabled, body.model, body.effort
    cfg.chat_daily_budget_eur, cfg.chat_max_rounds = Decimal(str(body.daily_budget_eur)), body.max_rounds
    cfg.chat_web_search, cfg.chat_web_search_max = body.web_search, body.web_search_max
    if body.depth:
        cfg.chat_depth = body.depth
    await s.commit()
    return await _chat_settings(s, cfg)

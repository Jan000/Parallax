"""Creator-Modus: Skript, Faktenkarten (PNG) und Quellenblock."""
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.creator import cards, generate as G
from app.db.models import CreatorOutput, LlmSettings
from app.db.session import get_session
from app.llm.budget import budget_state
from app.llm.credit import credit_state
from app.llm.client import api_key_configured, structured_call
from app.llm.pricing import DEFAULT_PRICES

router = APIRouter(tags=["creator"])


class CreatorIn(BaseModel):
    kind: Literal["story", "topic", "chat", "project"]
    ref_id: int
    seconds: int = Field(60, ge=20, le=1500)  # Vorschläge in generate.LENGTHS; ab generate.LONG_FROM Langform mit Kapiteln
    tone: Literal["sachlich", "locker", "jung"] = "sachlich"
    own_script: str | None = Field(None, max_length=6000)
    model: str | None = None
    override_budget: bool = False


async def _material(s, body: CreatorIn):
    try:
        m = await G.collect(s, body.kind, body.ref_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return m, *G.prompts(m, body.seconds, body.tone, body.own_script)


@router.post("/creator/preview")
async def preview(body: CreatorIn, s: AsyncSession = Depends(get_session)):
    from app.llm.quote import quote_models

    cfg = await s.get(LlmSettings, 1)
    m, system, user = await _material(s, body)
    extra = {}
    if G.is_long(body.seconds):
        from app.creator import longform as L

        m_text = await L.material(s, m, body.seconds)
        quotes = [_Q(q) for q in await L.quote(s, cfg, m_text, body.seconds, body.tone, list(DEFAULT_PRICES))]
        # grobe Einschätzung, ob das Material die Länge trägt (Analyse + Quelltexte, ~12 Zeichen je gesprochenes Wort)
        words = G.target_words(body.seconds)
        extra = {"long": True, "chapters": L.n_chapters(body.seconds), "material_chars": len(m_text),
                 "material_thin": len(m_text) < words * 12}
    else:
        quotes = await quote_models(s, cfg, list(DEFAULT_PRICES), system=system, user=user, schema=G.CreatorOut, purpose=G.PURPOSE,
                                    default_output=G.DEFAULT_OUTPUT, max_tokens=G.MAX_TOKENS)
    # wie bei der Story-Analyse: Guthaben- und Budget-Lage je Angebot, damit die App „Trotz Budget erstellen“ anbieten kann
    credit = await credit_state(s, cfg)
    budget = await budget_state(s, cfg)
    rest = max(min(budget.daily_budget - budget.spent_day, budget.monthly_budget - budget.spent_month), Decimal(0))
    return {"title": m.title, "sources": len(m.sources), "default_model": cfg.primary_model,
            "quotes": [{**q.dict(), "credit_ok": credit.allows(Decimal(str(q.max_usd))),
                        "within_budget": budget.level != "blocked" and Decimal(str(q.expected_eur)) <= rest} for q in quotes],
            "budget_remaining_eur": float(rest),
            "api_key_configured": api_key_configured(), "basis": await freshness(s, m), **extra}


class _Q:
    """Angebot der Langform (dict) mit derselben Schnittstelle wie llm.quote.Quote."""

    def __init__(self, d: dict) -> None:
        self.d = d
        self.max_usd = d["max_usd"]
        self.expected_eur = d["expected_eur"]

    def dict(self) -> dict:
        return dict(self.d)


async def freshness(s, m) -> list[dict]:
    """Stand je Material-Teil: Analysedatum, Modell, seither eingegangene Artikel, neuere Analyse."""
    from sqlalchemy import func

    from app.db.models import Article, Source, StoryAnalysis, TopicAnalysis

    out = []
    for p in m.parts:
        item = {**p, "new_articles": 0, "new_sources": 0, "newer_analysis": False}
        if p["kind"] == "story":
            an = await s.get(StoryAnalysis, p["analysis_id"])
            rows = (await s.execute(select(Article.id, Article.source_id, Article.fetched_at, Article.published_at)
                                    .where(Article.story_id == p["id"]))).all()
            used = set(an.input_article_ids or [])
            used_src = {r.source_id for r in rows if r.id in used}
            new = [r for r in rows if r.id not in used and (r.fetched_at or r.published_at) and (r.fetched_at or r.published_at) > an.created_at]
            item.update(new_articles=len(new), new_sources=len({r.source_id for r in new} - used_src), articles=len(used), sources=len(used_src))
        elif p["kind"] == "topic":
            from app.api.topics import _freshness

            t = await s.get(TopicAnalysis, p["analysis_id"])
            used_rows = (await s.execute(select(Article.published_at, Article.is_teaser_only, Source.name)
                                         .join(Source, Source.id == Article.source_id).where(Article.id.in_(t.article_ids or [])))).all()
            f = await _freshness(s, t, used_rows) or {}
            item.update(new_articles=f.get("new_articles", 0), new_sources=f.get("new_sources", 0), newer_analysis=bool(f.get("newer_analysis_id")),
                        articles=f.get("articles", 0), sources=f.get("sources", 0))
        out.append(item)
    return out


def _summary(x: CreatorOutput) -> dict:
    r = x.result or {}
    fr = x.freshness or {}
    return {"id": x.id, "kind": x.kind, "ref_id": x.ref_id, "title": r.get("title", ""), "words": r.get("words", 0), "seconds_est": r.get("seconds_est", 0),
            "status": x.status, "published_at": x.published_at, "created_at": x.created_at, "cards": len(r.get("cards") or []),
            "check": (r.get("check") or {}).get("status"), "problems": ((r.get("check") or {}).get("summary") or {}).get("problems", 0),
            "outdated": len(fr.get("outdated") or []), "verdict": (r.get("verdict") or {}).get("rating"),
            "chapters": len(r.get("chapters") or [])}


def _out(x: CreatorOutput) -> dict:
    r = {k: v for k, v in (x.result or {}).items() if k != "material"} if x.result else None  # Material nur intern (Nachbesserung)
    if r and "platforms" not in r:  # ältere Ergebnisse: abgeleitete Felder nachrechnen
        r = G.refresh(r)
    return {"id": x.id, "kind": x.kind, "ref_id": x.ref_id, "params": x.params, "result": r, "model": x.model,
            "cost_eur": float(x.cost_eur or 0), "created_at": x.created_at, "status": x.status, "published_at": x.published_at,
            "freshness": x.freshness}


@router.post("/creator")
async def create(body: CreatorIn, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    if body.model and body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    m, system, user = await _material(s, body)
    if G.is_long(body.seconds):
        return await _create_long(s, cfg, body, m)
    res = await structured_call(s, cfg, system=system, user=user, schema=G.CreatorOut, purpose=G.PURPOSE, ref_id=body.ref_id,
                                model=body.model, max_tokens=G.MAX_TOKENS, expected_output_tokens=G.DEFAULT_OUTPUT,
                                budget_mode="ignore" if body.override_budget else "auto")
    if res.status != "ok" or not res.parsed:
        raise HTTPException(409 if res.status == "blocked" else 502, res.detail or res.status)
    out, cost = res.parsed.model_dump(), Decimal(str(res.cost_eur or 0))
    if G.too_long(out, body.seconds):
        # Längenkontrolle: zu langes Skript mit einem kleinen Modell kürzen (ohne neue Aussagen)
        sys2, user2 = G.shorten_prompts(out, body.seconds)
        short = await structured_call(s, cfg, system=sys2, user=user2, schema=G.ScriptOut, purpose=G.PURPOSE, ref_id=body.ref_id,
                                      model=G.SHORTEN_MODEL, max_tokens=6000, effort="low", expected_output_tokens=800, budget_mode="ignore")
        cost += Decimal(str(short.cost_eur or 0))
        if short.status == "ok" and short.parsed and G.word_count(short.parsed.model_dump()) < G.word_count(out):
            out.update(short.parsed.model_dump())
            out["shortened"] = True
    result = G.finalize(out, m)
    result["check"] = {"status": "pending"}
    x = CreatorOutput(kind=body.kind, ref_id=body.ref_id, params=body.model_dump(exclude={"override_budget"}), result=result,
                      model=res.model, cost_eur=cost)
    s.add(x)
    await s.commit()
    from app.jobs.tasks import run_creator_check

    await run_creator_check.defer_async(output_id=x.id)
    return _out(x)


async def _create_long(s: AsyncSession, cfg: LlmSettings, body: CreatorIn, m) -> dict:
    """Langes Video (Exposé + Kapitel, creator/longform.py)."""
    from app.creator import longform as L

    try:
        out, model, cost = await L.make(s, cfg, m, body.seconds, body.tone, body.model, "ignore" if body.override_budget else "auto", body.ref_id)
    except RuntimeError as e:
        status, detail = (e.args + (None, None))[:2]
        raise HTTPException(409 if status == "blocked" else 502, detail or status) from e
    extra = out.pop("material_extra", "")
    result = G.finalize(out, m)
    result["material"] += extra  # Quelltext-Auszüge: Grundlage für Storyboard (Zitate/Textstellen) und Nachbesserung
    result["length"] = body.seconds
    result["check"] = {"status": "pending"}
    x = CreatorOutput(kind=body.kind, ref_id=body.ref_id, params=body.model_dump(exclude={"override_budget"}), result=result,
                      model=model, cost_eur=cost)
    s.add(x)
    await s.commit()
    from app.jobs.tasks import run_creator_check

    await run_creator_check.defer_async(output_id=x.id)
    return _out(x)


@router.get("/creator")
async def history(kind: str | None = None, ref_id: int | None = None, s: AsyncSession = Depends(get_session)):
    q = select(CreatorOutput).order_by(CreatorOutput.id.desc()).limit(30)
    if kind and ref_id:
        q = q.where(CreatorOutput.kind == kind, CreatorOutput.ref_id == ref_id)
    return [_out(x) for x in (await s.scalars(q)).all()]


@router.get("/creator/overview")
async def overview(s: AsyncSession = Depends(get_session)):
    """„Meine Videos“: alle Ergebnisse kompakt, neueste zuerst."""
    rows = (await s.scalars(select(CreatorOutput).order_by(CreatorOutput.id.desc()).limit(200))).all()
    return [_summary(x) for x in rows]


@router.get("/creator/{cid}")
async def get_one(cid: int, s: AsyncSession = Depends(get_session)):
    x = await s.get(CreatorOutput, cid)
    if x is None:
        raise HTTPException(404)
    return _out(x)


FORMATS = ("9x16", "4x5", "overlay")


def _profile(cfg: LlmSettings) -> cards.Profile:
    return cards.Profile(handle=cfg.creator_handle or "", accent=cards.hex_rgb(cfg.creator_accent))


async def _output(s, cid: int) -> CreatorOutput:
    x = await s.get(CreatorOutput, cid)
    if x is None or not x.result:
        raise HTTPException(404)
    return x


@router.get("/creator/{cid}/deck")
async def get_deck(cid: int, fmt: str | None = None, s: AsyncSession = Depends(get_session)):
    """Karten des Carousels mit Typ und Alt-Text (Bilder: /creator/{id}/slide/{n}.png)."""
    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    slides = G.deck(x.result)
    return {"format": fmt if fmt in FORMATS else cfg.creator_format,
            "slides": [{"n": n, "type": sl["type"], "alt": sl["alt"], "status": sl.get("status") or sl.get("rating"), "card": sl.get("card")}
                       for n, sl in enumerate(slides, 1)]}


@router.get("/creator/{cid}/slide/{n}.png")
async def slide(cid: int, n: int, fmt: str | None = None, s: AsyncSession = Depends(get_session)):
    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    slides = G.deck(x.result)
    if not 1 <= n <= len(slides):
        raise HTTPException(404)
    fmt = fmt if fmt in FORMATS else cfg.creator_format
    png = cards.render_slide(slides[n - 1], fmt, _profile(cfg), x.result.get("title") or "", n, len(slides), G._de_iso(x.result.get("stand")))
    return Response(png, media_type="image/png", headers={"Content-Disposition": f'inline; filename="parallax-{cid}-{n:02d}-{fmt}.png"'})


@router.get("/creator/{cid}/card/{n}.png")
async def card(cid: int, n: int, s: AsyncSession = Depends(get_session)):
    """Einzelne Faktenkarte (n = Index der Karte, nicht des Carousels) im Standardformat."""
    x = await _output(s, cid)
    slides = G.deck(x.result)
    idx = next((i for i, sl in enumerate(slides, 1) if sl.get("card") == n - 1), None)
    if idx is None:
        raise HTTPException(404)
    return await slide(cid, idx, None, s)


class EditSegment(BaseModel):
    text: str = Field(max_length=2000)
    refs: list[str] = Field(default_factory=list)
    card: int | None = None
    own: bool = False  # selbst geschrieben oder geändert (wird auch ohne Quelle geprüft)
    chapter: int | None = None  # Langform: Index in result.chapters


class EditCard(BaseModel):
    text: str = Field(max_length=400)
    status: Literal["belegt", "umstritten", "unklar", "meinung"]
    by: str = ""
    refs: list[str] = Field(default_factory=list)
    big: str = ""
    bars: list[G.Bar] = Field(default_factory=list)


class ChapterIn(BaseModel):
    title: str = Field(max_length=80)
    question: str = Field("", max_length=300)


class CreatorEdit(BaseModel):
    title: str = Field(max_length=200)
    hook: str = Field(max_length=1000)
    segments: list[EditSegment]
    outro: str = Field(max_length=1000)
    cards: list[EditCard]
    open_points: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    hook_variants: list[str] = Field(default_factory=list)
    title_variants: list[str] = Field(default_factory=list)
    # Videoskript: Folientexte der Urteilsszene und selbst festgelegte Zuordnung der Karten zu den Abschnitten
    verdict_claim: str | None = Field(None, max_length=1000)
    verdict_summary: str | None = Field(None, max_length=2000)
    video_cards_manual: bool | None = None
    chapters: list[ChapterIn] | None = None  # Langform: Kapiteltitel (Reihenfolge bleibt)


def _invalidate(r: dict) -> None:
    """Text geändert: Belegprüfung gilt als veraltet; Neutralitätshinweise einer früheren Prüfung der Fassung entfallen
    (Hinweise zum eigenen, eingefügten Skript aus der Erstellung bleiben)."""
    if r.get("check"):
        if r["check"].get("neutrality_checked"):
            r["neutrality"] = []
        r["check"] = {**r["check"], "status": "stale"}


TEXT_KEYS = ("title", "hook", "segments", "outro", "cards", "open_points")


@router.put("/creator/{cid}")
async def edit(cid: int, body: CreatorEdit, s: AsyncSession = Depends(get_session)):
    """Eigene Fassung speichern: Texte frei, Quellen-IDs nur aus dem Material. Die Belegprüfung gilt danach als veraltet."""
    x = await _output(s, cid)
    r = dict(x.result)
    known = set((r.get("sources") or {}).keys())
    new = body.model_dump()
    v_claim, v_summary, manual = new.pop("verdict_claim"), new.pop("verdict_summary"), new.pop("video_cards_manual")
    chapters = new.pop("chapters")
    if chapters is not None and r.get("chapters"):
        r["chapters"] = chapters[: len(r["chapters"])] + r["chapters"][len(chapters):]
    n_ch = len(r.get("chapters") or [])
    for sg in new["segments"]:
        if not (isinstance(sg.get("chapter"), int) and 0 <= sg["chapter"] < n_ch):
            sg.pop("chapter", None)
    if r.get("verdict") and (v_claim is not None or v_summary is not None):
        r["verdict"] = {**r["verdict"], **({"claim": v_claim.strip()} if v_claim is not None else {}),
                        **({"summary": v_summary.strip()} if v_summary is not None else {})}
    if manual is not None:
        r["video_cards_manual"] = manual
    for item in new["segments"] + new["cards"]:
        item["refs"] = [ref for ref in item["refs"] if ref in known]
    prev = {sg.get("text"): sg for sg in r.get("segments") or []}
    for sg in new["segments"]:
        # neuer oder geänderter Text = eigener Abschnitt; unveränderte behalten ihre Kennzeichnung
        sg["own"] = sg["own"] or sg["text"] not in prev or bool(prev[sg["text"]].get("own"))
    changed = any(new[k] != r.get(k) for k in TEXT_KEYS)
    if r.get("check") and new["segments"] != r.get("segments"):
        # Abschnitte gelöscht/eingefügt/geändert: Prüfergebnisse nur für unveränderte Abschnitte behalten (per Text zugeordnet)
        old = {sg.get("text"): it for sg, it in zip(r.get("segments") or [], r["check"].get("segments") or [], strict=False)}
        r["check"] = {**r["check"], "segments": [old.get(sg["text"]) for sg in new["segments"]]}
    r.update(new)
    r["edited_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    if (r.get("storyboard") or {}).get("beats") and changed:
        # Ankerwörter und Zahlen der Bausteine gegen den geänderten Text neu prüfen; was nicht mehr passt, entfällt
        from app.creator import storyboard as SB

        sb = r["storyboard"]
        beats, dropped = SB.validate(r, [{k: v for k, v in b.items() if k != "word"} for b in sb["beats"]], x.kind,
                                     next((b.get("items") for b in sb["beats"] if b.get("block") == "coverage"), None))
        r["storyboard"] = {**sb, "beats": beats, "dropped": (sb.get("dropped") or []) + dropped}
        if r.get("check"):
            r["check"] = {**r["check"], "beats": [None] * len(beats)}
    for sg in new["segments"]:  # Kartennummern nur im gültigen Bereich (1 … Anzahl Karten)
        if not (isinstance(sg.get("card"), int) and 1 <= sg["card"] <= len(new["cards"])):
            sg["card"] = None
    if changed:
        _invalidate(r)
    x.result = G.refresh(r)
    await s.commit()
    return _out(x)


class StatusIn(BaseModel):
    status: Literal["draft", "published"]


@router.put("/creator/{cid}/status")
async def set_status(cid: int, body: StatusIn, s: AsyncSession = Depends(get_session)):
    """Als veröffentlicht markieren: Parallax gleicht das Video dann 30 Tage lang mit neueren Analysen ab."""
    x = await _output(s, cid)
    x.status = body.status
    x.published_at = (x.published_at or datetime.now(UTC)) if body.status == "published" else None
    if body.status == "draft":
        x.freshness = None
    await s.commit()
    return _out(x)


class ReviseIn(BaseModel):
    target: str = Field(pattern=r"^(hook|outro|all|seg:\d{1,2})$")
    action: Literal["kuerzer", "einfacher", "lebendiger", "einstieg", "gegenposition", "belegen"]


@router.post("/creator/{cid}/revise")
async def revise(cid: int, body: ReviseIn, s: AsyncSession = Depends(get_session)):
    """Gezielte Nachbesserung eines Teils oder des ganzen Skripts mit Haiku (Bruchteil eines Cents); Belegprüfung gilt danach als veraltet."""
    x = await _output(s, cid)
    r = x.result
    if not r.get("material"):
        raise HTTPException(422, "Für dieses ältere Ergebnis fehlt das gespeicherte Material – bitte neu erstellen.")
    if body.target.startswith("seg:") and int(body.target[4:]) >= len(r.get("segments") or []):
        raise HTTPException(422, "Abschnitt nicht gefunden")
    cfg = await s.get(LlmSettings, 1)
    if body.action == "belegen":
        return await _ground(s, cfg, x, body.target)
    system, user, schema = G.revise_prompts(r, body.target, body.action)
    res = await structured_call(s, cfg, system=system, user=user, schema=schema, purpose=G.PURPOSE, ref_id=x.ref_id, model=G.SHORTEN_MODEL,
                                max_tokens=6000, effort="low", expected_output_tokens=600, budget_mode="ignore")
    if res.status != "ok" or not res.parsed:
        raise HTTPException(502, res.detail or res.status)
    new = G.apply_revision(r, body.target, res.parsed)
    new["edited_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    _invalidate(new)
    x.result = G.refresh(new)
    x.cost_eur = (x.cost_eur or Decimal(0)) + Decimal(str(res.cost_eur or 0))
    await s.commit()
    return _out(x)


async def _ground(s: AsyncSession, cfg: LlmSettings, x: CreatorOutput, target: str):
    """„Mit Quellen neu belegen“: Abschnitt anhand der Quelltexte (alle Quellen des Materials) neu formulieren, danach sofort
    erneut prüfen. Modell des Ergebnisses (sorgfältiges Lesen nötig), wenige Cent."""
    from app.creator.check import material_for
    from app.jobs.tasks import run_creator_check

    if not target.startswith("seg:"):
        raise HTTPException(422, "Neu belegen geht für Abschnitte des Skripts")
    r = dict(x.result)
    i = int(target[4:])
    mat = await material_for(s, r, None, [r["segments"][i].get("text", "")])
    if not mat:
        raise HTTPException(422, "Zu diesem Ergebnis sind keine Quelltexte mehr verfügbar")
    res = await structured_call(s, cfg, system=G.GROUND_SYSTEM, user=G.ground_prompt(r, i, mat), schema=G.GroundedPart, purpose=G.PURPOSE,
                                ref_id=x.ref_id, model=x.model or cfg.chat_model, max_tokens=8000, effort="low", expected_output_tokens=500,
                                budget_mode="ignore")
    if res.status != "ok" or not res.parsed:
        raise HTTPException(502, res.detail or res.status)
    known = set((r.get("sources") or {}).keys())
    segs = [dict(sg) for sg in r.get("segments") or []]
    segs[i] = {**segs[i], "text": res.parsed.text.strip(), "refs": [ref for ref in res.parsed.refs if ref in known] or segs[i].get("refs", [])}
    r["segments"] = segs
    r["edited_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    r["last_revision"] = {"target": target, "note": res.parsed.note.strip()[:300]}
    _invalidate(r)
    r["check"] = {**(r.get("check") or {}), "status": "pending"}
    x.result = G.refresh(r)
    x.cost_eur = (x.cost_eur or Decimal(0)) + Decimal(str(res.cost_eur or 0))
    await s.commit()
    await run_creator_check.defer_async(output_id=x.id, neutrality=False)
    return _out(x)


class CheckIn(BaseModel):
    neutrality: bool = True
    override_budget: bool = False  # Tagesbudget der Prüfung bewusst überschreiten


@router.post("/creator/{cid}/check")
async def recheck(cid: int, body: CheckIn, s: AsyncSession = Depends(get_session)):
    """Belegprüfung (und optional Neutralitätsprüfung) der aktuellen Fassung erneut ausführen (Haiku, < 1 Cent)."""
    x = await _output(s, cid)
    x.result = {**x.result, "check": {"status": "pending"}}
    await s.commit()
    from app.jobs.tasks import run_creator_check

    await run_creator_check.defer_async(output_id=x.id, neutrality=body.neutrality, override_budget=body.override_budget)
    return _out(x)


@router.get("/creator/{cid}/subtitles.srt")
async def subtitles(cid: int, s: AsyncSession = Depends(get_session)):
    x = await _output(s, cid)
    return Response(G.srt(x.result), media_type="application/x-subrip",
                    headers={"Content-Disposition": f'attachment; filename="parallax-{cid}-untertitel.srt"'})


class VideoIn(BaseModel):
    voice: bool = True  # False: ohne Stimme (eigene Tonspur), Zeiten nach Sprechtempo
    fmt: Literal["9x16", "4x5", "1x1", "16x9"] = "9x16"
    story: bool = False  # True: mit KI-Storyboard (Bausteine), sonst klassisch


class StoryboardIn(BaseModel):
    model: str | None = None
    override_budget: bool = False


class StoryboardEdit(BaseModel):
    beats: list[dict] = Field(max_length=60)


def _sb_out(r: dict) -> dict:
    from app.creator.storyboard import BLOCK_LABELS, BLOCKS

    sb = r.get("storyboard") or {}
    checks = (r.get("check") or {}).get("beats") or []
    beats = [{**b, "check": checks[i] if i < len(checks) else None} for i, b in enumerate(sb.get("beats") or [])]
    return {"beats": beats, "dropped": sb.get("dropped") or [], "model": sb.get("model"), "cost_eur": sb.get("cost_eur"),
            "created": sb.get("created"), "labels": BLOCK_LABELS, "help": BLOCKS}


async def _store_storyboard(s, x: CreatorOutput, beats: list[dict], dropped: list[dict], model: str | None, cost: float) -> dict:
    from app.creator import storyboard as SB
    from app.jobs.tasks import run_creator_check

    r = dict(x.result)
    r["storyboard"] = SB.finalize(r, beats, dropped, model, cost)
    chk = dict(r.get("check") or {})
    if chk:
        chk["beats"] = [None] * len(beats)
        r["check"] = chk
    x.result = r
    await s.commit()
    if any(SB.statement(b) and b.get("refs") for b in beats):
        await run_creator_check.defer_async(output_id=x.id, areas=["beats"])
    return _sb_out(r)


@router.get("/creator/{cid}/storyboard")
async def get_storyboard(cid: int, s: AsyncSession = Depends(get_session)):
    """KI-Storyboard des Videos (Bausteine mit Anker, Daten, Prüfergebnis) samt Liste der Bausteinarten."""
    return _sb_out((await _output(s, cid)).result)


@router.post("/creator/{cid}/storyboard")
async def make_storyboard(cid: int, body: StoryboardIn, s: AsyncSession = Depends(get_session)):
    """Storyboard von der KI erstellen lassen: Bausteine aus der Bibliothek, danach deterministisch geprüft."""
    from app.creator import storyboard as SB

    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    if body.model and body.model not in DEFAULT_PRICES:
        raise HTTPException(400, "Unbekanntes Modell")
    result, kind, ref_id = dict(x.result), x.kind, x.ref_id
    try:  # zweistufig: Schnittplan, dann Ausgestaltung je Bausteinfamilie (eigene Schemas, parallel)
        raw, missing, used, cost = await SB.make(s, cfg, result, kind, x.id, body.model, "ignore" if body.override_budget else "auto")
    except RuntimeError as e:
        status, detail = e.args
        raise HTTPException(409 if status == "blocked" else 502, detail or status) from e
    x = await _output(s, cid)
    cov = await SB.coverage_rows(s, kind, ref_id)
    beats, dropped = SB.validate(x.result, raw, kind, cov)
    beats, dropped2, img_cost = await _images(s, cfg, beats, x.id)
    return await _store_storyboard(s, x, beats, missing + dropped + dropped2, used, cost + img_cost)


async def _images(s: AsyncSession, cfg: LlmSettings, beats: list[dict], ref_id: int) -> tuple[list[dict], list[dict], float]:
    """Fotos und Personenbilder beschaffen (creator/images.py); schon gefundene Bilder bleiben (PUT ändert sie nicht)."""
    from app.creator import images as IMG

    todo = [i for i, b in enumerate(beats) if (b.get("block") in ("photo", "portrait") and not b.get("image"))
            or (b.get("block") == "people" and not all(it.get("image") for it in b.get("items") or []))]
    if not todo:
        return beats, [], 0.0
    x = await s.get(CreatorOutput, ref_id)
    r = (x.result if x else None) or {}
    context = " – ".join(t for t in (r.get("title"), r.get("material_title")) if t)
    done, dropped, cost = await IMG.resolve(s, cfg, [beats[i] for i in todo], ref_id, context=context)
    await s.commit()  # Buchung der Bildprüfung
    by_pos = {(b["part"], b.get("word")): b for b in done}
    out = []
    for i, b in enumerate(beats):
        if i in todo:
            nb = by_pos.get((b["part"], b.get("word")))
            if nb is None:
                continue  # kein passendes Foto → Baustein entfällt (Grund in dropped)
            out.append(nb)
        else:
            out.append(b)
    return out, dropped, cost


@router.put("/creator/{cid}/storyboard")
async def edit_storyboard(cid: int, body: StoryboardEdit, s: AsyncSession = Depends(get_session)):
    """Eigene Fassung des Storyboards: wird wie das KI-Storyboard geprüft (verworfene Bausteine mit Grund zurück)."""
    from app.creator import storyboard as SB

    x = await _output(s, cid)
    clean = []
    for b in body.beats:
        try:
            clean.append(SB.Beat.model_validate({k: v for k, v in b.items() if k not in ("word", "check", "_i")}).model_dump())
        except ValueError as e:
            raise HTTPException(422, f"Baustein ungültig: {e}") from e
    cov = await SB.coverage_rows(s, x.kind, x.ref_id)
    beats, dropped = SB.validate(x.result, clean, x.kind, cov)
    beats, dropped2, img_cost = await _images(s, await s.get(LlmSettings, 1), beats, x.id)
    x = await _output(s, cid)
    old = x.result.get("storyboard") or {}
    return await _store_storyboard(s, x, beats, dropped + dropped2, old.get("model"), float(old.get("cost_eur") or 0) + img_cost)


@router.delete("/creator/{cid}/storyboard")
async def delete_storyboard(cid: int, s: AsyncSession = Depends(get_session)):
    x = await _output(s, cid)
    r = dict(x.result)
    r.pop("storyboard", None)
    if r.get("check"):
        r["check"] = {k: v for k, v in r["check"].items() if k != "beats"}
    x.result = r
    await s.commit()
    return {"ok": True}


VIDEO_FORMATS = ("9x16", "4x5", "1x1", "16x9")


def _vfmt(fmt: str | None) -> str:
    return fmt if fmt in VIDEO_FORMATS else "9x16"


@router.get("/creator/{cid}/video")
async def video_state(cid: int, s: AsyncSession = Depends(get_session)):
    """Status der animierten Videos je Format: none | queued | running (progress 0..1) | done (stale = Inhalt seitdem
    geändert) | error."""
    from app.creator import video as V

    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    return {"formats": [V.state(x, cfg, f) for f in VIDEO_FORMATS], "labels": V.FORMAT_LABELS}


@router.post("/creator/{cid}/video")
async def video_render(cid: int, body: VideoIn, s: AsyncSession = Depends(get_session)):
    """Video in einem Format lokal rendern lassen (Job in der Queue „media“, ohne LLM-Kosten)."""
    from app.creator import video as V
    from app.jobs.tasks import render_creator_video

    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    states = V.all_states(x)
    v = states.get(body.fmt) or {}
    if v.get("status") in ("queued", "running") and v.get("requested") and \
            (datetime.now(UTC) - datetime.fromisoformat(v["requested"])).total_seconds() < 1800:  # hängengebliebene Aufträge nach 30 min neu
        return V.state(x, cfg, body.fmt)
    if body.story and not (x.result.get("storyboard") or {}).get("beats"):
        raise HTTPException(409, "Noch kein Storyboard – erst „Storyboard erstellen“")
    states[body.fmt] = {"status": "queued", "progress": 0.0, "voice": (cfg.creator_voice or "thorsten") if body.voice else None,
                        "story": body.story, "requested": datetime.now(UTC).isoformat(timespec="seconds")}
    x.video = states
    await s.commit()
    await render_creator_video.defer_async(output_id=cid, voice=body.voice, fmt=body.fmt, story=body.story)
    return V.state(x, cfg, body.fmt)


@router.get("/creator/{cid}/video.mp4")
async def video_file(cid: int, fmt: str | None = None, s: AsyncSession = Depends(get_session)):
    from app.creator import video as V

    x = await _output(s, cid)
    fmt = _vfmt(fmt)
    path = V.video_path(cid, fmt)
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="video/mp4", filename=f"parallax-{cid}-{fmt}.mp4", content_disposition_type="inline")


@router.get("/creator/{cid}/video/scenes")
async def video_scenes(cid: int, fmt: str | None = None, story: bool = False, s: AsyncSession = Depends(get_session)):
    """Szenen des Videos in Reihenfolge (Art, Abschnitte, Karte) für den Skript-Editor; Bilder: …/scene/{n}.png."""
    from app.creator import video as V

    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    vid = V.preview_video(x.result, V.settings_of(cfg)[0], _vfmt(fmt), story)
    from app.creator.voice import card_for_segments

    return {"format": _vfmt(fmt), "scenes": V.scene_list(vid), "segment_cards": card_for_segments(x.result)}


@router.get("/creator/{cid}/video/scene/{n}.png")
async def video_scene_png(cid: int, n: int, fmt: str | None = None, w: int = 540, story: bool = False, s: AsyncSession = Depends(get_session)):
    """Vorschau einer Szene (fertig aufgebaut, wie im Video) – ohne Stimme gerendert."""
    import asyncio

    from app.creator import video as V

    x = await _output(s, cid)
    cfg = await s.get(LlmSettings, 1)
    vid = await asyncio.to_thread(V.preview_video, x.result, V.settings_of(cfg)[0], _vfmt(fmt), story)
    if not 0 <= n < len(vid.scenes):
        raise HTTPException(404)
    png = await asyncio.to_thread(V.scene_png, vid, n, max(160, min(w, 1080)))
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


class CreatorSettings(BaseModel):
    creator_handle: str = Field("", max_length=60)
    creator_accent: str = Field("#E0A23A", pattern=r"^#[0-9A-Fa-f]{6}$")
    creator_format: Literal["9x16", "4x5", "overlay"] = "9x16"
    creator_tone: Literal["sachlich", "locker", "jung"] = "sachlich"
    creator_seconds: int = Field(60, ge=20, le=1500)
    creator_voice: Literal["thorsten", "kerstin"] = "thorsten"
    creator_speech_rate: float = Field(1.0, ge=0.8, le=1.25)


@router.get("/settings/creator")
async def get_creator_settings(s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    return CreatorSettings.model_validate(cfg, from_attributes=True).model_dump()


@router.put("/settings/creator")
async def put_creator_settings(body: CreatorSettings, s: AsyncSession = Depends(get_session)):
    cfg = await s.get(LlmSettings, 1)
    for k, v in body.model_dump().items():
        setattr(cfg, k, v.strip() if isinstance(v, str) else v)
    await s.commit()
    return CreatorSettings.model_validate(cfg, from_attributes=True).model_dump()


class ExplainIn(BaseModel):
    kind: Literal["story", "topic"]
    ref_id: int = Field(description="Story-ID bzw. ID der Themen-Analyse")
    level: Literal["einfach", "standard", "experte"] = "einfach"
    force: bool = False


@router.post("/explain")
async def explain(body: ExplainIn, s: AsyncSession = Depends(get_session)):
    """Erklärstufe mit Glossar, Vorgeschichte, Medienkompetenz-Hinweis und Gliederung (Haiku, < 1 Cent, gespeichert)."""
    from app.creator.explain import explain as run

    try:
        return await run(s, body.kind, body.ref_id, body.level, body.force)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e

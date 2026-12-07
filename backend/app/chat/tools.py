"""Werkzeuge des Recherche-Assistenten.

READ   – lesen aus der Datenbank, kostenlos, sofort ausgeführt
OUTPUT – erzeugen Anhänge (PDF), kostenlos, sofort
ACTION – haben Wirkung/Kosten → werden erst nach Bestätigung in der App ausgeführt (chat_actions)

Alle Links in Ergebnissen stammen aus der DB. Interne Verweise: parallax://story/<id>, parallax://topic/<id>, parallax://dossier/<id>.
"""

import json
from urllib.parse import urlparse

import httpx
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Article, Bubble, Dossier, DossierVersion, Source, Story, StoryAnalysis, StoryBubbleCoverage, StoryGroup, TopicAnalysis,
)

MAX_RESULT_CHARS = 16000


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat(timespec="minutes")
    if isinstance(v, BaseModel):
        return v.model_dump()
    return str(v)


def _dump(obj: Any) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=_iso)
    return s if len(s) <= MAX_RESULT_CHARS else s[:MAX_RESULT_CHARS] + ' …"(gekürzt)"'


# ---------------------------------------------------------------- Eingaben (validiert)
class SearchStories(BaseModel):
    query: str | None = Field(None, description="Suchbegriffe (Titel/Vorspann, ergänzt um semantische Suche); leer = aktuelle Storys")
    days: int = Field(3, ge=1, le=60, description="Zeitraum in Tagen")
    filter: Literal["all", "top", "blindspot"] = "all"
    min_sources: int = Field(2, ge=1, le=50)
    limit: int = Field(15, ge=1, le=40)


class StoryId(BaseModel):
    story_id: int


class SearchArticles(BaseModel):
    query: str = Field(min_length=2, description="Suchbegriffe oder eine Frage; gesucht wird in Titeln, Vorspann, Volltexten und Transkripten sowie semantisch (auch sprachübergreifend)")
    days: int = Field(7, ge=1, le=90)
    bubble: str | None = Field(None, description="Bubble-Slug, z. B. alternativ_rechts")
    media: Literal["all", "text", "video", "audio"] = "all"
    limit: int = Field(20, ge=1, le=50)


class SearchStudies(BaseModel):
    query: str = Field(min_length=3, description="Suchbegriffe; Fachbegriffe auf Englisch finden meist mehr")
    from_year: int | None = Field(None, ge=1900, le=2100)
    to_year: int | None = Field(None, ge=1900, le=2100)
    kind: Literal["all", "peer_reviewed", "preprint", "review"] = Field("all", description="peer_reviewed = Zeitschriftenartikel; review = Übersichtsarbeiten/Meta-Analysen")
    open_access: bool = Field(False, description="nur frei zugängliche Volltexte")
    sort: Literal["relevance", "cited", "recent"] = "relevance"
    limit: int = Field(8, ge=1, le=15)


class OverviewIn(BaseModel):
    query: str = Field(min_length=3, description="Forschungsfrage als Suchbegriffe, am besten englisch, z. B. 'minimum wage employment effects'")
    from_year: int | None = Field(None, ge=1900, le=2100)


class StudyId(BaseModel):
    study_id: str = Field(description="OpenAlex-ID (z. B. W4404654398) oder DOI")
    fulltext: bool = Field(False, description="Open-Access-Volltext laden (PDF/HTML), sonst nur Metadaten und Abstract")
    max_chars: int = Field(12000, ge=2000, le=40000)
    offset: int = Field(0, ge=0, description="Ab welchem Zeichen weiterlesen (fulltext_next_offset aus dem letzten Ergebnis)")


class VotesIn(BaseModel):
    query: str = Field(min_length=3, description="Stichwort im Titel der Abstimmung, z. B. Mindestlohn, Bürgergeld")
    parliament: str | None = Field(None, description="z. B. Bundestag, EU-Parlament, Bayern; leer = alle")
    limit: int = Field(4, ge=1, le=8)


class PoliticianIn(BaseModel):
    name: str = Field(min_length=3)


class QueryIn(BaseModel):
    query: str = Field(min_length=2)


class WikiIn(BaseModel):
    query: str = Field(min_length=2)
    lang: Literal["de", "en"] = "de"


class EurostatData(BaseModel):
    code: str = Field(description="Datensatz-Code aus eurostat_search, z. B. earn_mw_cur")
    filters: dict[str, list[str]] | None = Field(None, description="Dimension → Codes, z. B. {'geo': ['DE','FR'], 'currency': ['EUR']}")
    since: str | None = Field(None, description="Zeitraum ab, z. B. 2020 oder 2020-S1")
    rank: bool = Field(False, description="Werte absteigend sortieren und Platz angeben (für Ranglisten: geo-Filter weglassen, genau einen Zeitraum wählen)")


class DestatisTable(BaseModel):
    code: str = Field(description="Tabellen-Code aus destatis_search, z. B. 12411-0001")
    startyear: str | None = None


class DipIn(BaseModel):
    query: str = Field(min_length=3)
    kind: Literal["drucksache", "plenarprotokoll", "vorgang"] = "drucksache"


class UrlIn(BaseModel):
    url: str = Field(description="Link aus einem Werkzeug-Ergebnis (Faktencheck, Primärquelle, Studie)")
    max_chars: int = Field(10000, ge=2000, le=30000)


class ActorIn(BaseModel):
    name: str = Field(min_length=2, description="Person, Partei oder Organisation, wie in Artikeln genannt, z. B. 'Friedrich Merz'")
    days: int = Field(30, ge=1, le=365)


class AddToProject(BaseModel):
    project: str = Field(description="Name eines bestehenden Projekts (list_projects) oder eines neuen, das angelegt wird")
    kind: Literal["story", "topic", "dossier", "study", "article", "actor", "url", "note", "chat"]
    ref_id: int | None = Field(None, description="ID bei story/topic/dossier/study(db_id)/article; bei chat leer = dieses Gespräch")
    ref_text: str | None = Field(None, description="Akteursname bzw. URL")
    note: str | None = Field(None, description="Notiz/Befund in eigenen Worten (bei kind=note Pflicht)")


class ArchiveSearch(BaseModel):
    query: str | None = Field(None, description="Suchbegriffe in Titel/Abstract/Volltext; leer = zuletzt genutzte")
    limit: int = Field(10, ge=1, le=30)


class ArticleId(BaseModel):
    article_id: int
    max_chars: int = Field(6000, ge=500, le=20000)


class Empty(BaseModel):
    pass


class GroupId(BaseModel):
    group_id: int


class ListAnalyses(BaseModel):
    kind: Literal["story", "topic"] = "story"
    limit: int = Field(15, ge=1, le=50)


class TopicId(BaseModel):
    topic_id: int


class DossierId(BaseModel):
    dossier_id: int


class TopicAnalysisIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    days: int = Field(7, ge=1, le=90)
    depth: Literal["kompakt", "standard", "gruendlich", "maximal"] = "standard"


class CreateDossier(BaseModel):
    name: str = Field(min_length=2, max_length=128)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    entities: list[str] = Field(default_factory=list, max_length=30)
    description: str | None = None


class MakePdf(BaseModel):
    kind: Literal["story", "topic", "dossier"]
    id: int


# ---------------------------------------------------------------- READ
async def _bubbles(s: AsyncSession) -> dict[int, Bubble]:
    return {b.id: b for b in (await s.scalars(select(Bubble))).all()}


# ---------------------------------------------------------------- Suche (Wortsuche + semantisch)
SEM_FLOOR, SEM_BAND = 0.85, 0.05  # e5-small: Rauschen liegt bei ~0,82; nur Treffer nahe am besten Treffer zählen
RRF_K = 60


def search_tsquery(query: str) -> str | None:
    """Präfix-Suche mit leichter Grundformbildung: 'Wahlen in Sachsen' → 'wahl:* & sachs:*'
    (findet Wahl, Wahlen, Wahlkampf; Ukraine → ukrain:* findet auch Ukrainian)."""
    import re

    from app.llm.topics import _STOP

    out = []
    for w in re.findall(r"\w+", query.lower()):
        if len(w) < 3 or w in _STOP:
            continue
        if len(w) >= 6:
            w = re.sub(r"(en|er|es|e|n|s)$", "", w)
        out.append(f"{w}:*")
    return " & ".join(dict.fromkeys(out[:6])) or None


async def _semantic_ids(s: AsyncSession, query: str, since: datetime, limit: int, table: str = "articles") -> list[tuple[int, float]]:
    """Semantisch nächste Artikel (bzw. Storys) zum Suchbegriff, gefiltert mit dynamischer Schwelle."""
    import asyncio

    from app.nlp.enrich import embed_texts

    emb = str((await asyncio.to_thread(embed_texts, [query]))[0])
    await s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    await s.execute(text("SET LOCAL hnsw.ef_search = 200"))
    if table == "stories":
        sql = """SELECT id, 1 - (centroid <=> CAST(:e AS vector)) AS sim FROM stories
                 WHERE status = 'active' AND last_updated >= :since AND centroid IS NOT NULL
                 ORDER BY centroid <=> CAST(:e AS vector) LIMIT :lim"""
    else:
        sql = """SELECT id, 1 - (embedding <=> CAST(:e AS vector)) AS sim FROM articles
                 WHERE embedding IS NOT NULL AND state <> 'duplicate' AND fetched_at >= :since
                 ORDER BY embedding <=> CAST(:e AS vector) LIMIT :lim"""
    rows = (await s.execute(text(sql), {"e": emb, "since": since, "lim": limit})).all()
    if not rows:
        return []
    th = max(SEM_FLOOR, float(rows[0].sim) - SEM_BAND)
    return [(r.id, float(r.sim)) for r in rows if r.sim >= th]


def _rrf(*rankings: list[int]) -> dict[int, float]:
    score: dict[int, float] = {}
    for ranking in rankings:
        for i, x in enumerate(ranking):
            score[x] = score.get(x, 0.0) + 1.0 / (RRF_K + i + 1)
    return score


async def search_stories(s: AsyncSession, a: SearchStories, ctx: dict) -> dict:
    since = datetime.now(UTC) - timedelta(days=a.days)
    stmt = select(Story).where(Story.status == "active", Story.last_updated >= since, Story.source_count >= a.min_sources)
    if a.filter == "top":
        stmt = stmt.where(Story.is_top)
    elif a.filter == "blindspot":
        stmt = stmt.where(Story.blindspot_score > 0)
    if a.query:
        # Wortsuche in Titel/Vorspann (Präfix, Grundform) + semantisch über Story-Centroids, zusammengeführt per RRF
        tsq = search_tsquery(a.query)
        lex: list[int] = []
        if tsq:
            q = func.to_tsquery("simple", tsq)
            lex = list((await s.execute(
                stmt.with_only_columns(Story.id)
                .where(Story.id.in_(select(Article.story_id).where(Article.tsv.op("@@")(q), Article.fetched_at >= since)))
                .order_by(Story.relevance_score.desc()).limit(80)
            )).scalars())
        sem = [i for i, _ in await _semantic_ids(s, a.query, since, 40, "stories")]
        score = _rrf(lex, sem)
        if not score:
            stories = []
        else:
            cand = {x.id: x for x in (await s.scalars(stmt.where(Story.id.in_(list(score))))).all()}
            stories = sorted(cand.values(), key=lambda x: -score[x.id])[: a.limit]
    else:
        stories = (await s.scalars(stmt.order_by(Story.relevance_score.desc()).limit(a.limit))).all()
    bub = await _bubbles(s)
    ids = [x.id for x in stories]
    cov: dict[int, list[str]] = {}
    for sid, bid in (await s.execute(select(StoryBubbleCoverage.story_id, StoryBubbleCoverage.bubble_id).where(StoryBubbleCoverage.story_id.in_(ids)))).all():
        cov.setdefault(sid, []).append(bub[bid].slug)
    heads = dict((await s.execute(text(
        "SELECT DISTINCT ON (story_id) story_id, neutral_headline FROM story_analyses WHERE story_id = ANY(:ids) ORDER BY story_id, version DESC"
    ), {"ids": ids})).all())
    groups = dict((await s.execute(select(StoryGroup.id, StoryGroup.label))).all())
    return {"stories": [{
        "id": x.id, "link": f"parallax://story/{x.id}", "headline": heads.get(x.id) or x.title, "last_updated": x.last_updated,
        "articles": x.article_count, "sources": x.source_count, "bubbles_reporting": cov.get(x.id, []),
        "blindspot_missing_side": x.blindspot_side if x.blindspot_score > 0 else None, "is_top": x.is_top,
        "has_analysis": x.id in heads, "dachthema": groups.get(x.group_id), "ressort": x.category,
    } for x in stories], "hint": "Details mit get_story; Links als parallax://story/<id> setzen." if stories else NO_COVERAGE.format(days=a.days)}


async def get_story(s: AsyncSession, a: StoryId, ctx: dict) -> dict:
    from app.api.stories import get_story as api_get_story

    d = await api_get_story(a.story_id, s)
    bub = await _bubbles(s)
    an = d.analysis
    out: dict = {
        "id": d.id, "link": f"parallax://story/{d.id}", "headline": d.headline, "first_seen": d.first_seen, "last_updated": d.last_updated,
        "sources": d.source_count, "articles_total": d.article_count,
        "coverage": [{"bubble": bub[c.bubble_id].name, "sources": c.source_count, "articles": c.article_count} for c in d.coverage],
        "bubbles_missing": [bub[i].name for i in d.blind_bubble_ids],
        "text_basis": _text_basis(d.articles, bub),
        "articles": [{
            "id": x.id, "source": x.source_name, "bubble": bub[x.bubble_id].slug, "title": x.title, "published": x.published_at, "url": x.url,
            "text_kind": "transcript" if x.transcript in ("subtitles", "whisper", "mediathek") else ("teaser" if x.is_teaser_only else "fulltext"),
            **({"media": x.media_type} if x.media_type != "text" else {}),
            **({"used_in_analysis": True} if x.in_analysis else {}), **({"newer_than_analysis": True} if x.after_analysis else {}),
        } for x in d.articles[:40]],
    }
    if an:
        out["analysis"] = {
            "created_at": an.created_at, "model": an.model, "neutral_headline": an.neutral_headline, "summary": an.summary,
            "facts": an.facts, "claims": an.claims, "opinions": an.opinions, "framing": an.framing, "missing_context": an.missing_context,
            "basis": d.analysis_basis.model_dump() if d.analysis_basis else None,
            "note": "article_ids in facts/claims/framing verweisen auf articles[].id",
        }
    else:
        out["analysis"] = None
    return out


def _text_basis(articles, bub) -> dict:
    """Je Bubble: wie viele Artikel als Volltext/Transkript vorliegen und wie viele nur als Teaser."""
    out: dict[str, dict] = {}
    for x in articles:
        b = out.setdefault(bub[x.bubble_id].name, {"fulltext": 0, "teaser": 0})
        b["teaser" if x.is_teaser_only else "fulltext"] += 1  # Transkripte zählen als Volltext
    return out


NO_COVERAGE = ("Keine Treffer in den Parallax-Quellen der letzten {days} Tage. Das ist eine Abdeckungslücke, kein Gegenbeleg: "
               "andere Suchbegriffe (auch englisch) versuchen, sonst die Websuche nutzen und dem Nutzer sagen, dass keine Parallax-Quelle berichtet hat.")


def text_kind(a) -> str:
    """Was vom Artikel vorliegt: Volltext, Transkript oder nur Titel/Vorspann."""
    if getattr(a, "transcript_state", None) == "done":
        return "transcript"
    return "teaser" if a.is_teaser_only else "fulltext"


async def search_articles(s: AsyncSession, a: SearchArticles, ctx: dict) -> dict:
    """Hybrid: Wortsuche (Titel/Vorspann stark gewichtet, Volltext/Transkript schwächer) + semantische Suche, per RRF zusammengeführt."""
    since = datetime.now(UTC) - timedelta(days=a.days)

    def filtered(stmt):
        stmt = stmt.join(Source, Source.id == Article.source_id).join(Bubble, Bubble.id == Source.bubble_id).where(Article.fetched_at >= since)
        if a.bubble:
            stmt = stmt.where(Bubble.slug == a.bubble)
        if a.media != "all":
            stmt = stmt.where(Article.media_type == a.media)
        return stmt.where(Article.state != "duplicate")

    lex: list[int] = []
    tsq_s = search_tsquery(a.query)
    if tsq_s:
        tsq = func.to_tsquery("simple", tsq_s)
        rank = func.ts_rank(Article.tsv, tsq) + 0.4 * func.coalesce(func.ts_rank(Article.body_tsv, tsq), 0)
        lex = list((await s.execute(
            filtered(select(Article.id)).where(or_(Article.tsv.op("@@")(tsq), Article.body_tsv.op("@@")(tsq)))
            .order_by(rank.desc(), Article.published_at.desc().nulls_last()).limit(100)
        )).scalars())
    sem_all = await _semantic_ids(s, a.query, since, 100)
    sem_ids = [i for i, _ in sem_all]
    if sem_ids and (a.bubble or a.media != "all"):
        ok = set((await s.execute(filtered(select(Article.id)).where(Article.id.in_(sem_ids)))).scalars())
        sem_ids = [i for i in sem_ids if i in ok]
    score = _rrf(lex, sem_ids)
    top = sorted(score, key=lambda i: -score[i])[: a.limit]
    rows = {x.id: (x, name, slug) for x, name, slug in (await s.execute(
        select(Article, Source.name, Bubble.slug).join(Source, Source.id == Article.source_id).join(Bubble, Bubble.id == Source.bubble_id)
        .where(Article.id.in_(top))
    )).all()} if top else {}
    lex_set, sem_set = set(lex), set(sem_ids)
    out = []
    for i in top:
        if i not in rows:
            continue
        x, name, slug = rows[i]
        out.append({
            "id": x.id, "source": name, "bubble": slug, "title": x.title, "lead": (x.lead or "")[:300], "published": x.published_at,
            "url": x.url_canonical, "story_id": x.story_id, "text_kind": text_kind(x),
            "match": "wort+semantisch" if i in lex_set and i in sem_set else ("wort" if i in lex_set else "semantisch"),
            **({"media": x.media_type} if x.media_type != "text" else {}),
        })
    return {"articles": out, "hint": ("Volltext/Transkript mit get_article. text_kind=teaser: nur Titel/Vorspann bekannt."
                                      if out else NO_COVERAGE.format(days=a.days))}


async def get_article(s: AsyncSession, a: ArticleId, ctx: dict) -> dict:
    art = await s.get(Article, a.article_id)
    if art is None:
        return {"error": "Artikel nicht gefunden"}
    src = await s.get(Source, art.source_id)
    body = art.body_text or art.lead or ""
    return {
        "id": art.id, "source": src.name if src else None, "title": art.title, "published": art.published_at, "url": art.url_canonical,
        "story_id": art.story_id, "media": art.media_type,
        "text_kind": text_kind(art),
        "text": body[: a.max_chars], "truncated": len(body) > a.max_chars,
    }


async def search_studies(s: AsyncSession, a: SearchStudies, ctx: dict) -> dict:
    from app.research import studies

    try:
        res = await studies.search(s, a.query, from_year=a.from_year, to_year=a.to_year, kind=a.kind, open_access=a.open_access, sort=a.sort, limit=a.limit)
    except studies.StudyError as e:
        return {"error": str(e)}
    res["hint"] = "Quelle: OpenAlex. citation_percentile = Zitationen im Vergleich zu Arbeiten gleichen Fachs und Jahrgangs. Details/Volltext mit get_study."
    return res


async def research_overview(s: AsyncSession, a: OverviewIn, ctx: dict) -> dict:
    from app.research import studies

    try:
        return await studies.overview(s, a.query, from_year=a.from_year)
    except studies.StudyError as e:
        return {"error": str(e)}


async def get_study(s: AsyncSession, a: StudyId, ctx: dict) -> dict:
    from app.research import studies

    try:
        return await studies.get(s, a.study_id, fulltext=a.fulltext, max_chars=a.max_chars, offset=a.offset)
    except studies.StudyError as e:
        return {"error": str(e)}


async def search_study_archive(s: AsyncSession, a: ArchiveSearch, ctx: dict) -> dict:
    from app.research.archive import search_archive

    return {"studies": await search_archive(s, a.query, a.limit), "hint": "Bereits archivierte Studien; Details/Volltext mit get_study (ohne erneuten Abruf)."}


async def _primary(call):
    from app.research.primary import SourceError

    try:
        return await call
    except (SourceError, httpx.HTTPError, ValueError, KeyError) as e:
        return {"error": f"Quelle nicht erreichbar oder Antwort unerwartet ({e if isinstance(e, SourceError) else type(e).__name__})"}


async def parliament_votes(s: AsyncSession, a: VotesIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.votes(a.query, a.parliament, a.limit))


async def politician_profile(s: AsyncSession, a: PoliticianIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.politician(a.name))


async def search_factchecks(s: AsyncSession, a: QueryIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.factchecks(s, a.query))


async def wikipedia(s: AsyncSession, a: WikiIn, ctx: dict) -> dict:
    from app.research import primary

    res = await _primary(primary.wikipedia(a.query, a.lang))
    if "error" in res:  # in der anderen Sprache nachsehen (z. B. ausländische Themen nur auf Englisch)
        other = "en" if a.lang == "de" else "de"
        alt = await _primary(primary.wikipedia(a.query, other))
        if "error" not in alt:
            alt["note"] = f"Kein Treffer in der {a.lang}-Wikipedia, daher {other}."
            return alt
    return res


class SatIn(BaseModel):
    query: str = Field(min_length=2, description="Name (z. B. RISAT-1, ISS) oder NORAD-Katalognummer")


async def satellite_catalog(s: AsyncSession, a: SatIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.satellite(a.query))


async def eurostat_search(s: AsyncSession, a: QueryIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.eurostat_search(a.query))


async def eurostat_data(s: AsyncSession, a: EurostatData, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.eurostat_data(a.code, a.filters, a.since, rank=a.rank))


async def destatis_search(s: AsyncSession, a: QueryIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.destatis_search(a.query))


async def destatis_table(s: AsyncSession, a: DestatisTable, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.destatis_table(a.code, a.startyear))


async def bundestag_documents(s: AsyncSession, a: DipIn, ctx: dict) -> dict:
    from app.research import primary

    return await _primary(primary.dip_search(a.query, a.kind))


async def actor_profile(s: AsyncSession, a: ActorIn, ctx: dict) -> dict:
    from app.research import actors

    p = dict(await actors.profile(s, a.name, a.days))
    p["link"] = f"parallax://actor/{a.name}"
    p.pop("by_day", None)
    return p


async def read_url(s: AsyncSession, a: UrlIn, ctx: dict) -> dict:
    """Webseite/PDF im Volltext lesen (öffentliche Adressen, Bot-Sperren werden respektiert)."""
    from app.research.studies import _fulltext

    try:
        text, kind, _data = await _fulltext(a.url.strip())
    except Exception as e:  # noqa: BLE001
        return {"error": f"Abruf fehlgeschlagen ({type(e).__name__})"}
    if not text:
        return {"error": f"Kein Text abrufbar: {kind}", "url": a.url}
    return {"url": a.url, "kind": kind, "text": text[: a.max_chars], "truncated": len(text) > a.max_chars}


async def topic_overview(s: AsyncSession, a: Empty, ctx: dict) -> dict:
    from app.api.groups import topic_index

    return {"ressorts": await topic_index(s), "hint": "Storys eines Dachthemas mit get_topic_group."}


async def get_topic_group(s: AsyncSession, a: GroupId, ctx: dict) -> dict:
    from app.api.groups import get_group

    g = await get_group(a.group_id, s)
    g["stories"] = [{"id": c.id, "link": f"parallax://story/{c.id}", "headline": c.headline, "last_updated": c.last_updated,
                     "sources": c.source_count, "has_analysis": c.has_analysis} for c in g["stories"]]
    return g


async def list_analyses(s: AsyncSession, a: ListAnalyses, ctx: dict) -> dict:
    if a.kind == "topic":
        rows = (await s.scalars(select(TopicAnalysis).order_by(TopicAnalysis.created_at.desc()).limit(a.limit))).all()
        return {"topic_analyses": [{
            "id": t.id, "link": f"parallax://topic/{t.id}", "query": t.query, "days": t.days, "status": t.status,
            "title": (t.result or {}).get("title"), "model": t.model, "created_at": t.created_at,
        } for t in rows]}
    rows = (await s.execute(
        select(StoryAnalysis.story_id, StoryAnalysis.neutral_headline, StoryAnalysis.model, StoryAnalysis.created_at)
        .order_by(StoryAnalysis.created_at.desc()).limit(a.limit)
    )).all()
    return {"story_analyses": [{"story_id": r[0], "link": f"parallax://story/{r[0]}", "headline": r[1], "model": r[2], "created_at": r[3]} for r in rows]}


async def get_topic_analysis(s: AsyncSession, a: TopicId, ctx: dict) -> dict:
    from app.api.topics import get_topic

    d = await get_topic(a.topic_id, s)
    d.pop("thinking", None)
    d.pop("thinking_de", None)
    d["link"] = f"parallax://topic/{a.topic_id}"
    return d


async def list_dossiers(s: AsyncSession, a: Empty, ctx: dict) -> dict:
    rows = (await s.scalars(select(Dossier).order_by(Dossier.name))).all()
    return {"dossiers": [{"id": d.id, "link": f"parallax://dossier/{d.id}", "name": d.name, "keywords": d.keywords, "active": d.active,
                          "last_update_at": d.last_update_at} for d in rows]}


async def get_dossier(s: AsyncSession, a: DossierId, ctx: dict) -> dict:
    d = await s.get(Dossier, a.dossier_id)
    if d is None:
        return {"error": "Dossier nicht gefunden"}
    v = await s.scalar(select(DossierVersion).where(DossierVersion.dossier_id == d.id).order_by(DossierVersion.version.desc()).limit(1))
    ticker = (await s.execute(text(
        """SELECT a.id, a.title, s.name, a.published_at, a.url_canonical FROM dossier_ticker t JOIN articles a ON a.id = t.article_id
           JOIN sources s ON s.id = a.source_id WHERE t.dossier_id = :d ORDER BY t.matched_at DESC LIMIT 15"""
    ), {"d": d.id})).all()
    return {
        "id": d.id, "link": f"parallax://dossier/{d.id}", "name": d.name, "keywords": d.keywords,
        "current_version": None if v is None else {
            "version": v.version, "created_at": v.created_at, "model": v.model, "status_summary": v.status_summary,
            "confirmed_facts": v.confirmed_facts, "contested_narratives": v.contested_narratives, "timeline": v.timeline[-15:],
            "open_questions": v.open_questions,
        },
        "latest_ticker": [{"article_id": r[0], "title": r[1], "source": r[2], "published": r[3], "url": r[4]} for r in ticker],
    }


# ---------------------------------------------------------------- OUTPUT
async def make_pdf(s: AsyncSession, a: MakePdf, ctx: dict) -> dict:
    path = {"story": f"/stories/{a.id}/export.pdf", "topic": f"/topics/{a.id}/export.pdf", "dossier": f"/dossiers/{a.id}/export.pdf"}[a.kind]
    ctx.setdefault("attachments", []).append({"type": "pdf", "title": f"PDF ({a.kind} {a.id})", "path": path})
    return {"ok": True, "attachment": path, "hint": "Die App zeigt den Anhang zum Öffnen/Teilen an."}


async def export_chat_pdf(s: AsyncSession, a: Empty, ctx: dict) -> dict:
    path = f"/chat/sessions/{ctx['session_id']}/export.pdf"
    ctx.setdefault("attachments", []).append({"type": "pdf", "title": "Gesprächsprotokoll (PDF)", "path": path})
    return {"ok": True, "attachment": path}


# ---------------------------------------------------------------- ACTION (Bestätigung)
async def quote_analyze_story(s: AsyncSession, a: StoryId) -> tuple[str, dict | None]:
    from app.llm.analysis import preview_story

    st = await s.get(Story, a.story_id)
    if st is None:
        raise ValueError("Story nicht gefunden")
    return f"Story-Analyse: „{(st.title or '')[:90]}“", await preview_story(a.story_id)


async def run_analyze_story(s: AsyncSession, a: StoryId, model: str | None, override: bool) -> dict:
    from app.llm.analysis import analyze_story

    res = await analyze_story(a.story_id, model=model, override_budget=override)
    out = {"status": res.status, "model": res.model, "cost_eur": float(res.cost_eur), "detail": res.detail}
    if res.status == "ok":
        out["hint"] = "Analyse fertig – mit get_story lesen."
    return out


async def quote_topic(s: AsyncSession, a: TopicAnalysisIn) -> tuple[str, dict | None]:
    from app.llm import topics

    p = await topics.preview(a.query.strip(), a.days, a.depth)
    return f"Themen-Analyse „{a.query}“ ({a.days} Tage, {a.depth}), {p.get('selected_articles', 0)} Artikel", p


async def run_topic(s: AsyncSession, a: TopicAnalysisIn, model: str | None, override: bool) -> dict:
    from app.api.topics import TopicCreate, create

    r = await create(TopicCreate(query=a.query, days=a.days, depth=a.depth, model=model, override_budget=override))
    return {"status": "queued", "topic_id": r["id"], "link": f"parallax://topic/{r['id']}",
            "hint": "Läuft im Hintergrund (1–3 Min.). Ergebnis später mit get_topic_analysis abrufen."}


async def quote_dossier_update(s: AsyncSession, a: DossierId) -> tuple[str, dict | None]:
    from app.dossier.update import preview

    d = await s.get(Dossier, a.dossier_id)
    if d is None:
        raise ValueError("Dossier nicht gefunden")
    return f"Dossier „{d.name}“ fortschreiben", await preview(a.dossier_id)


async def run_dossier_update(s: AsyncSession, a: DossierId, model: str | None, override: bool) -> dict:
    from app.api.dossiers import UpdateRequest, start_update

    await start_update(a.dossier_id, UpdateRequest(model=model, override_budget=override), s)
    return {"status": "queued", "link": f"parallax://dossier/{a.dossier_id}", "hint": "Läuft im Hintergrund; danach get_dossier."}


async def quote_create_dossier(s: AsyncSession, a: CreateDossier) -> tuple[str, dict | None]:
    return f"Dossier anlegen: „{a.name}“ (Stichwörter: {', '.join(a.keywords[:8]) or '–'})", None


async def run_create_dossier(s: AsyncSession, a: CreateDossier, model: str | None, override: bool) -> dict:
    from app.api.dossiers import DossierIn, create_dossier

    d = await create_dossier(DossierIn(name=a.name, keywords=a.keywords, entities=a.entities, description=a.description), s)
    did = d.id if hasattr(d, "id") else d["id"]
    return {"status": "created", "dossier_id": did, "link": f"parallax://dossier/{did}"}


async def quote_save_story(s: AsyncSession, a: StoryId) -> tuple[str, dict | None]:
    st = await s.get(Story, a.story_id)
    if st is None:
        raise ValueError("Story nicht gefunden")
    return f"Story merken: „{(st.title or '')[:90]}“", None


async def run_save_story(s: AsyncSession, a: StoryId, model: str | None, override: bool) -> dict:
    from app.api.library import save_story

    await save_story(a.story_id, s)
    return {"status": "saved"}


async def list_projects(s: AsyncSession, a: Empty, ctx: dict) -> dict:
    from app.api.projects import list_projects as lp

    return {"projects": await lp(s)}


async def _project_id(s: AsyncSession, name: str, create: bool) -> int | None:
    from app.db.models import Project

    p = await s.scalar(select(Project).where(func.lower(Project.name) == name.strip().lower()))
    if p or not create:
        return p.id if p else None
    p = Project(name=name.strip())
    s.add(p)
    await s.flush()
    return p.id


async def quote_add_to_project(s: AsyncSession, a: AddToProject) -> tuple[str, dict | None]:
    exists = await _project_id(s, a.project, create=False)
    what = {"story": "Story", "topic": "Themen-Analyse", "dossier": "Dossier", "study": "Studie", "article": "Artikel", "actor": "Akteur",
            "url": "Link", "note": "Notiz", "chat": "dieses Gespräch"}[a.kind]
    return f"{what} zum Projekt „{a.project}“ hinzufügen" + ("" if exists else " (neues Projekt)"), None


async def run_add_to_project(s: AsyncSession, a: AddToProject, model: str | None, override: bool, ctx: dict | None = None) -> dict:
    from app.api.projects import ItemIn, add

    pid = await _project_id(s, a.project, create=True)
    ref_id = a.ref_id if a.kind != "chat" else (a.ref_id or (ctx or {}).get("session_id"))
    x = await add(s, pid, ItemIn(kind=a.kind, ref_id=ref_id, ref_text=a.ref_text, note=a.note, title=(a.note or "")[:80] if a.kind == "note" else None))
    return {"status": "added", "project_id": pid, "item_id": x.id}


# ---------------------------------------------------------------- Register
class Tool:
    def __init__(self, name: str, kind: str, schema: type[BaseModel], description: str, label: str, fn=None, quote=None, run=None):
        self.name, self.kind, self.schema, self.description, self.label = name, kind, schema, description, label
        self.fn, self.quote, self.run = fn, quote, run

    def definition(self) -> dict:
        schema = self.schema.model_json_schema()
        schema.pop("title", None)
        for p in schema.get("properties", {}).values():
            p.pop("title", None)
        return {"name": self.name, "description": self.description, "input_schema": schema, "eager_input_streaming": True}

    def parse(self, raw: Any) -> BaseModel:
        if not isinstance(raw, dict):
            raise ValidationError.from_exception_data("input", [])
        return self.schema.model_validate(raw)


TOOLS: list[Tool] = [
    Tool("search_stories", "read", SearchStories, "Storys (Ereignis-Cluster über viele Quellen) suchen oder die wichtigsten aktuellen auflisten. Liefert Bubble-Abdeckung, Blindspots, ob eine Analyse existiert.", "Suche Storys", search_stories),
    Tool("get_story", "read", StoryId, "Details einer Story: Abdeckung je Bubble, Originalartikel mit URLs, vorhandene Analyse samt Stand (Datum, Modell, Datenbasis, neuere Artikel).", "Lese Story", get_story),
    Tool("search_articles", "read", SearchArticles, "Einzelne Artikel/Videos/Podcasts suchen: Wortsuche in Titel, Vorspann, Volltext und Transkript plus semantische Suche (findet auch Umschreibungen und englische Berichte). Optional je Bubble oder Medientyp.", "Suche Artikel", search_articles),
    Tool("get_article", "read", ArticleId, "Volltext bzw. Transkript eines Artikels/Videos/Podcasts lesen.", "Lese Artikel", get_article),
    Tool("search_studies", "read", SearchStudies, "Wissenschaftliche Studien suchen (OpenAlex: Zeitschriftenartikel, Preprints, Reviews). Liefert Art, Studiendesign, Zitationen, Geldgeber, Rückzüge, Abstract-Auszug, DOI-Link.", "Suche Studien", search_studies),
    Tool("research_overview", "read", OverviewIn, "Forschungsstand zu einer Frage: Meta-Analysen/systematische Übersichten, Experimente, meistzitierte und neueste Arbeiten, sortiert nach Evidenzstufe. Erste Wahl bei „Was sagt die Forschung …?“.", "Ermittle Forschungsstand", research_overview),
    Tool("get_study", "read", StudyId, "Eine Studie im Detail: vollständiger Abstract, optional frei zugänglicher Volltext (wird dauerhaft archiviert; lange Texte abschnittsweise über offset).", "Lese Studie", get_study),
    Tool("search_study_archive", "read", ArchiveSearch, "Im eigenen Studien-Archiv suchen (alle früher gefundenen/gelesenen Studien, inkl. Volltext; kostenlos, ohne Kontingent).", "Suche im Studien-Archiv", search_study_archive),
    Tool("search_factchecks", "read", QueryIn, "Faktenchecks zu einer Behauptung suchen (tagesschau Faktenfinder, BR Faktenfuchs, CORRECTIV, Mimikama u. a.).", "Suche Faktenchecks", search_factchecks),
    Tool("parliament_votes", "read", VotesIn, "Namentliche Abstimmungen in Bundestag, Landtagen und EU-Parlament (abgeordnetenwatch): Ergebnis und Stimmen je Fraktion.", "Suche Abstimmungen", parliament_votes),
    Tool("actor_profile", "read", ActorIn, "Akteursprofil aus den eigenen Artikeln: wörtliche Zitate mit Quelle/Datum (wer hat wann was gesagt), Erwähnungen je Bubble, zugehörige Storys, oft gemeinsam genannte Akteure.", "Lese Akteursprofil", actor_profile),
    Tool("politician_profile", "read", PoliticianIn, "Profil einer/eines Abgeordneten: Partei, Mandate, Nebentätigkeiten (abgeordnetenwatch).", "Lese Abgeordnetenprofil", politician_profile),
    Tool("eurostat_search", "read", QueryIn, "Amtliche EU-Statistiken (Eurostat) finden: Suche im Datensatz-Verzeichnis (deutsche Titel).", "Suche Eurostat", eurostat_search),
    Tool("eurostat_data", "read", EurostatData, "Werte eines Eurostat-Datensatzes abrufen, gefiltert nach Dimensionen (z. B. Land, Zeitraum). Für Vergleiche wie „höchste in Europa“ alle Länder eines Zeitraums mit rank=true abrufen statt einer Auswahl.", "Lese Eurostat-Daten", eurostat_data),
    Tool("destatis_search", "read", QueryIn, "Tabellen des Statistischen Bundesamts (Destatis/GENESIS) finden.", "Suche Destatis", destatis_search),
    Tool("destatis_table", "read", DestatisTable, "Werte einer Destatis-Tabelle abrufen (nur mit Destatis-Konto, sonst Link).", "Lese Destatis-Tabelle", destatis_table),
    Tool("bundestag_documents", "read", DipIn, "Bundestag-Dokumente (DIP): Drucksachen (Gesetzentwürfe, Anträge, Anfragen), Plenarprotokolle, Vorgänge.", "Suche Bundestag-Dokumente", bundestag_documents),
    Tool("read_url", "read", UrlIn, "Eine verlinkte Seite oder ein PDF aus einem Werkzeug-Ergebnis im Volltext lesen (z. B. Faktencheck, Pressemitteilung, Gesetzestext).", "Lese Webseite", read_url),
    Tool("satellite_catalog", "read", SatIn, "Satellitenkatalog (CelesTrak): Start, Betreiberland, Wiedereintritt/Absturz-Datum und letzte Bahnhöhe von Satelliten, Raketenstufen und Trümmern.", "Suche im Satellitenkatalog", satellite_catalog),
    Tool("wikipedia", "read", WikiIn, "Hintergrund aus Wikipedia (Begriffe, Vorgeschichte, Personen) – Tertiärquelle, nicht als Beleg für Strittiges.", "Lese Wikipedia", wikipedia),
    Tool("topic_overview", "read", Empty, "Alle aktuellen Dachthemen je Ressort (Überblick über die Nachrichtenlage).", "Lese Themenübersicht", topic_overview),
    Tool("get_topic_group", "read", GroupId, "Storys eines Dachthemas.", "Lese Dachthema", get_topic_group),
    Tool("list_analyses", "read", ListAnalyses, "Zuletzt erstellte Story- oder Themen-Analysen auflisten.", "Liste Analysen", list_analyses),
    Tool("get_topic_analysis", "read", TopicId, "Ergebnis und Stand einer Themen-Analyse.", "Lese Themen-Analyse", get_topic_analysis),
    Tool("list_dossiers", "read", Empty, "Alle Dossiers (beobachtete Themen) auflisten.", "Liste Dossiers", list_dossiers),
    Tool("get_dossier", "read", DossierId, "Aktueller Lagebericht eines Dossiers und die neuesten Ticker-Meldungen.", "Lese Dossier", get_dossier),
    Tool("make_pdf", "output", MakePdf, "PDF einer Story-, Themen- oder Dossier-Analyse als Anhang bereitstellen (kostenlos).", "Erzeuge PDF", make_pdf),
    Tool("export_chat_pdf", "output", Empty, "Dieses Gespräch als PDF-Protokoll bereitstellen (kostenlos).", "Erzeuge Gesprächs-PDF", export_chat_pdf),
    Tool("analyze_story", "action", StoryId, "Neue LLM-Analyse einer Story erstellen (kostet Geld; der Nutzer bestätigt mit Kostenangebot und Modellwahl).", "Story-Analyse", quote=quote_analyze_story, run=run_analyze_story),
    Tool("start_topic_analysis", "action", TopicAnalysisIn, "Themen-Analyse über viele Storys starten (kostet Geld; Bestätigung nötig; läuft im Hintergrund).", "Themen-Analyse", quote=quote_topic, run=run_topic),
    Tool("update_dossier", "action", DossierId, "Lagebericht eines Dossiers mit neuen Meldungen fortschreiben (kostet Geld; Bestätigung nötig).", "Dossier-Update", quote=quote_dossier_update, run=run_dossier_update),
    Tool("create_dossier", "action", CreateDossier, "Neues Dossier mit Live-Ticker anlegen (Bestätigung nötig).", "Dossier anlegen", quote=quote_create_dossier, run=run_create_dossier),
    Tool("list_projects", "read", Empty, "Recherche-Projekte des Nutzers auflisten (Name, Anzahl Einträge).", "Liste Projekte", list_projects),
    Tool("add_to_project", "action", AddToProject, "Material oder eine Notiz zu einem Recherche-Projekt hinzufügen (legt das Projekt bei Bedarf an; Bestätigung nötig, kostenlos).", "Zu Projekt hinzufügen", quote=quote_add_to_project, run=run_add_to_project),
    Tool("save_story", "action", StoryId, "Story in der Bibliothek merken (Bestätigung nötig).", "Story merken", quote=quote_save_story, run=run_save_story),
]
BY_NAME = {t.name: t for t in TOOLS}


def definitions() -> list[dict]:
    return [t.definition() for t in TOOLS]


def label_for(name: str, inp: dict) -> str:
    t = BY_NAME.get(name)
    base = t.label if t else name
    host = urlparse(inp["url"]).hostname if isinstance(inp.get("url"), str) else None
    hint = next((v for v in (inp.get("query"), inp.get("name"), host, inp.get("code"), inp.get("study_id"), inp.get("story_id"),
                             inp.get("article_id"), inp.get("dossier_id"), inp.get("topic_id"), inp.get("group_id")) if v), None)
    return f"{base}: {hint}" if hint else base


async def run_read(s: AsyncSession, tool: Tool, inp: BaseModel, ctx: dict) -> str:
    return _dump(await tool.fn(s, inp, ctx))

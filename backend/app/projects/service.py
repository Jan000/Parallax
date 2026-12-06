"""Recherche-Projekte: Einträge auflösen, Quellen sammeln, Quellenverzeichnis erzeugen.

Quellenverzeichnis (APA 7, Harvard, DIN ISO 690, BibTeX, RIS) aus:
- Storys/Themen-Analysen/Dossiers: die Artikel, auf die sich die jeweilige Analyse stützt (sonst die Artikel der Story),
- Studien aus dem Studien-Archiv (Autoren, Jahr, Zeitschrift, DOI),
- einzelnen Artikeln und gespeicherten Links.
Eigene KI-Analysen sind keine zitierfähigen Quellen; sie werden nicht ins Verzeichnis aufgenommen.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import (
    Article, ChatSession, Dossier, DossierVersion, ProjectItem, Source, Story, StoryAnalysis, Study, TopicAnalysis,
)

KINDS = ("story", "topic", "dossier", "chat", "study", "article", "actor", "url", "note")
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]
MAX_PER_ITEM = 30


@dataclass
class Ref:
    kind: str  # web | article
    title: str
    url: str | None = None
    publisher: str | None = None  # Medium bzw. Website
    date: datetime | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    journal: str | None = None
    doi: str | None = None

    @property
    def key(self) -> str:
        base = (self.authors[0].split()[-1] if self.authors else (self.publisher or "quelle"))
        base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
        word = re.sub(r"\W", "", (self.title.split() or ["x"])[0].lower())
        return re.sub(r"\W", "", base.lower())[:20] + str(self.year or (self.date.year if self.date else "")) + word[:12]


async def title_of(s, kind: str, ref_id: int | None, ref_text: str | None) -> str:
    if kind == "story" and ref_id:
        st = await s.get(Story, ref_id)
        an = await s.scalar(select(StoryAnalysis.neutral_headline).where(StoryAnalysis.story_id == ref_id).order_by(StoryAnalysis.version.desc()).limit(1))
        return an or (st.title if st else f"Story {ref_id}")
    if kind == "topic" and ref_id:
        t = await s.get(TopicAnalysis, ref_id)
        return ((t.result or {}).get("title") or t.query) if t else f"Themen-Analyse {ref_id}"
    if kind == "dossier" and ref_id:
        d = await s.get(Dossier, ref_id)
        return d.name if d else f"Dossier {ref_id}"
    if kind == "chat" and ref_id:
        c = await s.get(ChatSession, ref_id)
        return c.title if c else f"Gespräch {ref_id}"
    if kind == "study" and ref_id:
        x = await s.get(Study, ref_id)
        return x.title if x else f"Studie {ref_id}"
    if kind == "article" and ref_id:
        a = await s.get(Article, ref_id)
        return a.title if a else f"Artikel {ref_id}"
    return ref_text or kind


async def _articles(s, ids: list[int]) -> list[Ref]:
    if not ids:
        return []
    rows = (await s.execute(select(Article, Source.name).join(Source, Source.id == Article.source_id).where(Article.id.in_(ids[:MAX_PER_ITEM])))).all()
    return [Ref("web", a.title, a.url_canonical, name, a.published_at or a.fetched_at) for a, name in rows]


async def refs_for(s, it: ProjectItem) -> list[Ref]:
    if it.kind == "story" and it.ref_id:
        ids = await s.scalar(select(StoryAnalysis.input_article_ids).where(StoryAnalysis.story_id == it.ref_id).order_by(StoryAnalysis.version.desc()).limit(1))
        if not ids:
            ids = list((await s.scalars(select(Article.id).where(Article.story_id == it.ref_id).limit(MAX_PER_ITEM))).all())
        return await _articles(s, list(ids))
    if it.kind == "topic" and it.ref_id:
        t = await s.get(TopicAnalysis, it.ref_id)
        return await _articles(s, list(t.article_ids or [])) if t else []
    if it.kind == "dossier" and it.ref_id:
        ids = await s.scalar(select(DossierVersion.input_article_ids).where(DossierVersion.dossier_id == it.ref_id).order_by(DossierVersion.version.desc()).limit(1))
        return await _articles(s, list(ids or []))
    if it.kind == "article" and it.ref_id:
        return await _articles(s, [it.ref_id])
    if it.kind == "study" and it.ref_id:
        x = await s.get(Study, it.ref_id)
        if not x:
            return []
        m = x.meta or {}
        doi = (x.doi or "").strip() or None
        return [Ref("article", x.title or "", m.get("url") or (f"https://doi.org/{doi}" if doi else None), m.get("publisher"), None,
                    [a for a in (m.get("authors") or []) if a != "et al."], x.year, m.get("venue"), doi)]
    if it.kind == "url" and it.ref_text:
        host = re.sub(r"^www\.", "", re.sub(r"^https?://([^/]+).*", r"\1", it.ref_text))
        return [Ref("web", it.title or it.ref_text, it.ref_text, host, None)]  # Veröffentlichungsdatum unbekannt → „o. D.“
    return []


async def collect(s, items: list[ProjectItem]) -> list[Ref]:
    seen, out = set(), []
    for it in items:
        for r in await refs_for(s, it):
            k = r.doi or r.url or r.title
            if k not in seen:
                seen.add(k)
                out.append(r)
    out.sort(key=lambda r: ((r.authors[0].split()[-1] if r.authors else (r.publisher or "")).lower(), r.title.lower()))
    return out


# ---------------------------------------------------------------- Formate
def _de_date(d: datetime | None) -> str:
    return f"{d.day}. {MONTHS[d.month - 1]} {d.year}" if d else "o. D."


def _surname_initials(name: str) -> str:
    parts = name.split()
    if len(parts) < 2:
        return name
    return f"{parts[-1]}, " + " ".join(p[0] + "." for p in parts[:-1])


def _apa_authors(a: list[str]) -> str:
    names = [_surname_initials(x) for x in a]
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def _t(title: str) -> str:
    """Titel mit Satzende – kein zusätzlicher Punkt nach „?“/„!“/„.“."""
    return title if title.rstrip()[-1:] in "?!.…" else title + "."


def fmt(r: Ref, style: str, accessed: datetime) -> str:
    acc = accessed.strftime("%d.%m.%Y")
    if r.kind == "article":  # wissenschaftliche Arbeit
        doi = f"https://doi.org/{r.doi}" if r.doi else (r.url or "")
        au = r.authors or ["o. A."]
        if style == "apa":
            return f"{_apa_authors(au)} ({r.year or 'o. J.'}). {_t(r.title)} " + (f"*{r.journal}*. " if r.journal else "") + doi
        if style == "harvard":
            who = _surname_initials(au[0]) + (" et al." if len(au) > 2 else (f" und {_surname_initials(au[1])}" if len(au) == 2 else ""))
            return f"{who} ({r.year or 'o. J.'}) '{r.title}'" + (f", *{r.journal}*" if r.journal else "") + (f". doi: {r.doi}" if r.doi else f". Verfügbar unter: {doi}")
        # DIN ISO 690
        who = "; ".join(f"{x.split()[-1].upper()}, {' '.join(x.split()[:-1])}" for x in au[:3]) + (" et al." if len(au) > 3 else "")
        return f"{who}. {_t(r.title)} " + (f"{r.journal}. " if r.journal else "") + f"{r.year or 'o. J.'}" + (f". DOI: {r.doi}" if r.doi else (f". Verfügbar unter: {doi}" if doi else ""))
    pub = r.publisher or "o. A."
    if style == "apa":
        d = f"{r.date.year}, {r.date.day}. {MONTHS[r.date.month - 1]}" if r.date else "o. D."
        return f"{pub}. ({d}). *{r.title}*{'' if _t(r.title) == r.title else '.'} {r.url or ''}".strip()
    if style == "harvard":
        return f"{pub} ({r.date.year if r.date else 'o. J.'}) *{r.title}*, {_de_date(r.date)}. Verfügbar unter: {r.url} (Zugriff: {acc})."
    return f"{pub.upper()}. {r.title} [online]. {_de_date(r.date)} [Zugriff am: {acc}]. Verfügbar unter: {r.url}"


def _bib_escape(t: str) -> str:
    return t.replace("{", "\\{").replace("}", "\\}").replace("&", "\\&").replace("%", "\\%")


def bibtex(refs: list[Ref], accessed: datetime) -> str:
    out, keys = [], set()
    for r in refs:
        k = r.key or "quelle"
        while k in keys:
            k += "a"
        keys.add(k)
        if r.kind == "article":
            fields = {"author": " and ".join(r.authors) or None, "title": r.title, "journal": r.journal, "year": r.year, "doi": r.doi,
                      "url": None if r.doi else r.url}
            typ = "article"
        else:
            fields = {"author": "{" + (r.publisher or "") + "}", "title": r.title, "date": r.date.date().isoformat() if r.date else None,
                      "url": r.url, "urldate": accessed.date().isoformat(), "organization": r.publisher}
            typ = "online"
        body = ",\n".join(f"  {f} = {{{_bib_escape(str(v)) if not str(v).startswith('{') else v}}}" for f, v in fields.items() if v)
        out.append(f"@{typ}{{{k},\n{body}\n}}")
    return "\n\n".join(out) + "\n"


def ris(refs: list[Ref], accessed: datetime) -> str:
    out = []
    for r in refs:
        lines = [f"TY  - {'JOUR' if r.kind == 'article' else 'ELEC'}"]
        lines += [f"AU  - {a.split()[-1]}, {' '.join(a.split()[:-1])}" for a in r.authors]
        if r.kind != "article" and r.publisher:
            lines.append(f"AU  - {r.publisher}")
        lines.append(f"TI  - {r.title}")
        if r.journal:
            lines.append(f"JO  - {r.journal}")
        if r.year or r.date:
            lines.append(f"PY  - {r.year or r.date.year}")
        if r.date:
            lines.append(f"DA  - {r.date:%Y/%m/%d}")
        if r.doi:
            lines.append(f"DO  - {r.doi}")
        if r.url:
            lines.append(f"UR  - {r.url}")
        lines.append(f"Y2  - {accessed:%Y/%m/%d}")
        lines.append("ER  - ")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


def bibliography(refs: list[Ref], style: str, accessed: datetime | None = None) -> str:
    from dataclasses import replace

    from app.creator.generate import clean_url

    accessed = accessed or datetime.now(UTC)
    refs = [replace(r, url=clean_url(r.url)) for r in refs]  # Tracking-Parameter (utm_…, maca …) gehören nicht ins Verzeichnis
    if style == "bibtex":
        return bibtex(refs, accessed)
    if style == "ris":
        return ris(refs, accessed)
    return "\n".join(fmt(r, style, accessed) for r in refs)

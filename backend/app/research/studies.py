"""Wissenschaftliche Studien für den Recherche-Assistenten (OpenAlex, kostenlos).

OpenAlex indexiert rund 250 Mio. Arbeiten (Zeitschriftenartikel, Preprints, Reviews, Berichte) mit
Metadaten, die für eine neutrale Einordnung wichtig sind: Studiendesign, Peer-Review-Status (Preprint
oder Zeitschrift), Zitationen im Fachvergleich, Rückzüge, Geldgeber, Open-Access-Volltexte.

Ohne API-Key teilt sich der Server ein kleines Tagesbudget (≈ 100 Suchen); mit kostenlosem Key
(OPENALEX_API_KEY in deploy/.env) etwa zehnmal so viel. Volltexte werden nur von Open-Access-Quellen
geladen (HTML per trafilatura, PDF per pypdf), mit Größen- und Adressprüfung.

Volltext-Reihenfolge: eigenes Archiv → Europe PMC → CORE (OpenAlex-Treffer per DOI, Feld fullText bzw.
downloadUrl; CORE_API_KEY, Personal: 1.000 Tokens/Tag) → Open-Access-Fundstellen direkt.

Archiv: Jede je gefundene Studie bleibt in der Tabelle `studies` (Metadaten, vollständiger Abstract,
Volltext), Originaldateien unter /data/media/studies/. Erneute Fragen kosten keine API-Abrufe.
"""
from __future__ import annotations

import io
import ipaddress
import logging
import os
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

API = "https://api.openalex.org"
UA = "Parallax/1.0 (private news reader)"
MAX_DOWNLOAD = 25 * 1024 * 1024
MAX_TEXT = 2_000_000  # Volltext im Archiv (Zeichen)
STUDY_DIR = Path(os.environ.get("PARALLAX_MEDIA_DIR", "/data/media")) / "studies"
RETRY_AFTER = timedelta(days=7)  # erfolglose Volltextsuche frühestens dann wiederholen
FIELDS = (
    "id,doi,title,publication_year,publication_date,type,language,authorships,primary_location,best_oa_location,"
    "open_access,cited_by_count,citation_normalized_percentile,fwci,is_retracted,study_designs,funders,"
    "abstract_inverted_index,primary_topic,referenced_works_count,locations,ids"
)
TYPES = {"peer_reviewed": "article", "preprint": "preprint", "review": "review"}


class StudyError(Exception):
    pass


def _params(**kw) -> dict:
    p = {k: v for k, v in kw.items() if v is not None}
    if key := os.environ.get("OPENALEX_API_KEY"):
        p["api_key"] = key
    return p


async def _get(path: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": UA}) as c:
        r = await c.get(API + path, params=_params(**params))
    if r.status_code == 429:
        raise StudyError("Tageskontingent der Studiensuche (OpenAlex) erschöpft; morgen wieder verfügbar oder kostenlosen API-Key hinterlegen.")
    if r.status_code == 404:
        raise StudyError("Studie nicht gefunden")
    if r.status_code >= 400:
        raise StudyError(f"OpenAlex antwortet mit HTTP {r.status_code}")
    return r.json()


def abstract(inv: dict[str, list[int]] | None) -> str:
    """OpenAlex speichert Abstracts als invertierten Index (Wort → Positionen)."""
    if not inv:
        return ""
    pos: dict[int, str] = {}
    for word, idx in inv.items():
        for i in idx:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def _short_id(w: dict) -> str:
    return (w.get("id") or "").rsplit("/", 1)[-1]


DESIGNS = {  # OpenAlex-Studiendesign → (Evidenzstufe, deutscher Name); 1 = stärkste Evidenz
    "meta-analysis": (1, "Meta-Analyse"),
    "systematic-review": (1, "Systematische Übersichtsarbeit"),
    "randomized-controlled-trial": (2, "Randomisierte kontrollierte Studie"),
    "clinical-trial": (3, "Klinische Studie (nicht randomisiert)"),
    "observational-study": (4, "Beobachtungsstudie"),
    "case-report": (5, "Fallbericht"),
    "study-protocol": (None, "Studienprotokoll (noch ohne Ergebnisse)"),
}
LEVEL_TEXT = {1: "stark (Zusammenfassung vieler Studien)", 2: "hoch (Experiment mit Zufallszuteilung)", 3: "mittel (Experiment ohne Zufallszuteilung)",
              4: "begrenzt (Zusammenhang, nicht unbedingt Ursache)", 5: "gering (Einzelfall)"}


def evidence(w: dict) -> dict:
    """Evidenzstufe aus Studiendesign und Publikationsart (OpenAlex)."""
    found = [DESIGNS[d["id"].rsplit("/", 1)[-1]] for d in (w.get("study_designs") or []) if d.get("id", "").rsplit("/", 1)[-1] in DESIGNS]
    levels = [lv for lv, _ in found if lv]
    level = min(levels) if levels else None
    out: dict[str, Any] = {"level": level, "designs": [n for _, n in found]}
    if level:
        out["strength"] = LEVEL_TEXT[level]
    elif w.get("type") == "review":
        out["designs"].append("Übersichtsarbeit (nicht systematisch)")
    if w.get("type") == "preprint":
        out["peer_review"] = "nein (Preprint)"
    return out


def summarize(w: dict, abstract_chars: int = 700) -> dict[str, Any]:
    """Kompakte, für das Modell lesbare Darstellung einer Arbeit."""
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    oa = w.get("open_access") or {}
    best = w.get("best_oa_location") or {}
    auth = w.get("authorships") or []
    names = [a["author"]["display_name"] for a in auth[:4] if a.get("author")]
    insts: list[str] = []
    for a in auth:
        for i in a.get("institutions") or []:
            if i.get("display_name") and i["display_name"] not in insts:
                insts.append(i["display_name"])
    pct = (w.get("citation_normalized_percentile") or {}).get("value")
    ab = abstract(w.get("abstract_inverted_index"))
    out: dict[str, Any] = {
        "id": _short_id(w),
        "title": w.get("title"),
        "year": w.get("publication_year"),
        "date": w.get("publication_date"),
        "type": w.get("type"),
        "peer_reviewed_venue": w.get("type") in ("article", "review") and src.get("type") == "journal",
        "venue": src.get("display_name"),
        "publisher": src.get("host_organization_name"),
        "authors": names + (["et al."] if len(auth) > 4 else []),
        "institutions": insts[:4],
        "language": w.get("language"),
        "evidence": evidence(w),
        "topic": (w.get("primary_topic") or {}).get("display_name"),
        "cited_by": w.get("cited_by_count"),
        "citation_percentile": round(pct * 100) if pct is not None else None,
        "funders": [f.get("display_name") for f in (w.get("funders") or []) if f.get("display_name")][:5],
        "url": w.get("doi") or loc.get("landing_page_url"),
        "open_access": oa.get("is_oa", False),
        "oa_url": oa.get("oa_url") or best.get("pdf_url") or best.get("landing_page_url"),
        "abstract": ab[:abstract_chars] + (" …" if len(ab) > abstract_chars else ""),
    }
    if w.get("is_retracted"):
        out["retracted"] = True
    if src.get("is_suspected_hijacked"):
        out["warning"] = "Zeitschrift steht im Verdacht, gekapert zu sein (Hijacked Journal)"
    return {k: v for k, v in out.items() if v not in (None, [], "")}


async def search_by(s, query: str, *, author: str | None = None, institution: str | None = None,
                    from_year: int | None = None, limit: int = 3) -> list[dict]:
    """Gezielte Suche: Thema + Autor bzw. Institution (OpenAlex sucht Namen nicht im Volltext)."""
    filters = ["is_paratext:false"] + ([f"from_publication_date:{from_year}-01-01"] if from_year else [])
    if author:
        a = await _get("/authors", {"search": author, "per_page": 1, "select": "id"})
        if a.get("results"):
            filters.append(f"authorships.author.id:{_short_id(a['results'][0])}")
    elif institution:
        i = await _get("/institutions", {"search": institution, "per_page": 1, "select": "id"})
        if i.get("results"):
            filters.append(f"authorships.institutions.id:{_short_id(i['results'][0])}")
    if len(filters) == 1 + (1 if from_year else 0):
        return []
    d = await _get("/works", {"search": query, "filter": ",".join(filters), "per_page": limit, "select": FIELDS})
    for w in d.get("results", []):
        await _upsert(s, w, used=False)
    await s.commit()
    return [summarize(w) for w in d.get("results", [])]


async def overview(s, query: str, *, from_year: int | None = None) -> dict:
    """Forschungsstand: Übersichtsarbeiten/Meta-Analysen, Experimente, meistzitierte und neueste Arbeiten – nach Evidenzstufe."""
    import asyncio

    base = ["is_paratext:false"] + ([f"from_publication_date:{from_year}-01-01"] if from_year else [])
    since10 = f"from_publication_date:{datetime.now(UTC).year - 10}-01-01"
    since2 = f"from_publication_date:{datetime.now(UTC).year - 2}-01-01"
    queries = {
        "reviews": base + ["study_designs.id:meta-analysis|systematic-review"],
        "experiments": base + ["study_designs.id:randomized-controlled-trial|clinical-trial"],
        "most_cited": base + [since10],
        "recent": base + [since2],
    }
    sorts = {"most_cited": "cited_by_count:desc", "recent": "publication_date:desc"}

    async def run(key: str):
        d = await _get("/works", {"search": query, "filter": ",".join(queries[key]), "per_page": 6, "select": FIELDS, "sort": sorts.get(key)})
        return key, d.get("results", []), (d.get("meta") or {}).get("count")

    res = await asyncio.gather(*(run(k) for k in queries), return_exceptions=True)
    seen: dict[str, dict] = {}
    counts = {}
    for r in res:
        if isinstance(r, Exception):
            continue
        key, works, n = r
        counts[key] = n
        for w in works:
            sid = _short_id(w)
            if sid not in seen:
                await _upsert(s, w, used=False)
                seen[sid] = {**summarize(w, 400), "found_as": key}
    await s.commit()
    items = sorted(seen.values(), key=lambda x: ((x.get("evidence") or {}).get("level") or 9, -(x.get("cited_by") or 0)))
    return {
        "counts": counts, "studies": items,
        "hint": "Nach Evidenzstufe sortiert (1 = Meta-Analysen/systematische Übersichten … 5 = Fallberichte; ohne Stufe = Design unbekannt). "
                "Fasse zusammen, worin die stärksten Belege übereinstimmen und wo sie sich widersprechen; Preprints als nicht begutachtet kennzeichnen.",
    }


async def search(
    s, query: str, *, from_year: int | None = None, to_year: int | None = None, kind: str = "all",
    open_access: bool = False, sort: str = "relevance", limit: int = 8,
) -> dict:
    filters = ["is_paratext:false"]
    if from_year:
        filters.append(f"from_publication_date:{from_year}-01-01")
    if to_year:
        filters.append(f"to_publication_date:{to_year}-12-31")
    if kind in TYPES:
        filters.append(f"type:{TYPES[kind]}")
    if open_access:
        filters.append("is_oa:true")
    order = {"cited": "cited_by_count:desc", "recent": "publication_date:desc"}.get(sort)
    d = await _get("/works", {"search": query, "filter": ",".join(filters), "per_page": limit, "select": FIELDS, "sort": order})
    results = d.get("results", [])
    for w in results:
        await _upsert(s, w, used=False)
    await s.commit()
    return {
        "total": (d.get("meta") or {}).get("count"),
        "studies": [summarize(w) for w in results],
    }


def _public_url(url: str) -> bool:
    """Nur http(s) zu öffentlichen Adressen (keine internen Dienste abrufen)."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except OSError:
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


async def _fulltext(url: str) -> tuple[str, str, bytes | None]:
    """Open-Access-Volltext laden; liefert (Text, Art, Originaldaten) oder ("", Grund, None)."""
    # curl_cffi mit Chrome-TLS-Fingerabdruck: viele Verlage (z. B. MDPI) sperren sonst Python-Clients.
    # JavaScript-Prüfungen (Anubis, Cloudflare-Challenges) werden nicht umgangen, nur erkannt.
    import asyncio
    from urllib.parse import urljoin

    from curl_cffi.requests import AsyncSession

    buf = bytearray()
    ctype = ""
    async with AsyncSession(impersonate="chrome", timeout=40) as c:
        for _hop in range(6):  # Weiterleitungen einzeln prüfen (nur öffentliche Adressen)
            if not await asyncio.to_thread(_public_url, url):
                return "", "Adresse nicht erlaubt", None
            r = await c.get(url, allow_redirects=False, stream=True)
            try:
                loc = r.headers.get("location")
                if 300 <= r.status_code < 400 and loc:
                    url = urljoin(url, loc)
                    continue
                if r.status_code >= 400:
                    return "", f"HTTP {r.status_code}", None
                ctype = r.headers.get("content-type", "")
                async for chunk in r.aiter_content():
                    buf += chunk
                    if len(buf) > MAX_DOWNLOAD:
                        return "", "Datei zu groß", None
                if r.status_code != 200 and len(buf) < 20000:
                    return "", "Bot-Schutz der Website", None  # z. B. 203 mit Prüfseite
                break
            finally:
                await r.aclose()
        else:
            return "", "zu viele Weiterleitungen", None
    data = bytes(buf)
    if "pdf" in ctype or data[:5] == b"%PDF-":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            parts, n = [], 0
            for page in reader.pages[:400]:
                t = page.extract_text() or ""
                parts.append(t)
                n += len(t)
                if n >= MAX_TEXT:
                    break
            text = "\n".join(parts)[:MAX_TEXT].strip()
            return (text, "pdf", data) if text else ("", "PDF ohne Textebene (Scan)", data)
        except Exception as e:  # noqa: BLE001 – kaputte PDFs sind häufig
            return "", f"PDF nicht lesbar ({type(e).__name__})", None
    import trafilatura

    text = trafilatura.extract(data.decode(errors="replace"), include_comments=False, favor_recall=True) or ""
    if len(text) < 3000 and any(m in text.lower() for m in BOT_MARKERS):
        return "", "Bot-Schutz der Website", None
    return (text[:MAX_TEXT], "html", data) if text else ("", "kein Text gefunden", None)


BOT_MARKERS = ("not a bot", "anubis", "captcha", "just a moment", "verify you are human", "access denied", "enable javascript", "checking your browser", "are you a robot", "preparing to download")


async def _europepmc(pmcid: str) -> tuple[str, bytes | None]:
    """Volltext über die offene Europe-PMC-Schnittstelle (Biomedizin/Lebenswissenschaften)."""
    import re

    pid = pmcid.rsplit("/", 1)[-1]
    if not pid.upper().startswith("PMC"):
        pid = "PMC" + pid
    async with httpx.AsyncClient(timeout=httpx.Timeout(10, read=60), headers={"User-Agent": UA}) as c:
        r = await c.get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pid}/fullTextXML")
    if r.status_code != 200:
        return "", None
    parts = re.findall(r"<abstract\b.*?</abstract>|<body\b.*?</body>", r.text, flags=re.S)
    xml = re.sub(r"<(ref-list|table-wrap|fig)\b.*?</\1>", " ", "\n".join(parts) or r.text, flags=re.S)
    xml = re.sub(r"</(p|title|sec)>", "\n", xml)
    text = re.sub(r"<[^>]+>", " ", xml)
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
    return text[:MAX_TEXT], r.content


def _oa_candidates(w: dict) -> list[str]:
    """Frei zugängliche Fundstellen, direkte PDFs zuerst (Repositorien sind oft weniger gesperrt als Verlage)."""
    locs = [w.get("best_oa_location") or {}] + [l for l in (w.get("locations") or []) if l.get("is_oa")]
    pdfs = [l["pdf_url"] for l in locs if l.get("pdf_url")]
    pages = [l["landing_page_url"] for l in locs if l.get("landing_page_url")]
    oa = (w.get("open_access") or {}).get("oa_url")
    urls: list[str] = []
    for u in pdfs + ([oa] if oa else []) + pages:
        if u not in urls:
            urls.append(u)
    return urls[:4]


async def _core(doi: str | None, title: str | None) -> tuple[str, str | None, list[str]]:
    """CORE nach Volltext fragen (per DOI, sonst exakter Titel). Liefert (Text, Link, weitere downloadUrls)."""
    key = os.environ.get("CORE_API_KEY")
    if not key or not (doi or title):
        return "", None, []
    q = f'doi:"{doi}"' if doi else f'title:"{title}"'
    async with httpx.AsyncClient(timeout=httpx.Timeout(10, read=60), headers={"Authorization": f"Bearer {key}", "User-Agent": UA}) as c:
        r = await c.get("https://api.core.ac.uk/v3/search/works/", params={"q": q, "limit": 3})
    if r.status_code == 429:
        raise StudyError("CORE-Tageskontingent erschöpft")
    if r.status_code != 200:
        return "", None, []
    downloads = []
    for w in r.json().get("results", []):
        if w.get("fullText") and len(w["fullText"]) > 2000:
            return w["fullText"][:MAX_TEXT], f"https://core.ac.uk/works/{w['id']}", [w["downloadUrl"]] if w.get("downloadUrl") else []
        if w.get("downloadUrl"):
            downloads.append(w["downloadUrl"])
    return "", None, downloads


def _normalize(study_id: str) -> tuple[str, str | None, str | None]:
    """→ (OpenAlex-Pfad, OpenAlex-ID, DOI)"""
    sid = study_id.strip()
    if sid.lower().startswith(("10.", "doi:", "https://doi.org/", "http://doi.org/")):
        doi = sid.split("doi.org/")[-1].removeprefix("doi:").lower()
        return "doi:" + doi, None, doi
    oid = sid.rsplit("/", 1)[-1].upper()
    return oid, oid, None


async def _find(s, oid: str | None, doi: str | None):
    from sqlalchemy import select

    from app.db.models import Study

    if oid:
        return await s.scalar(select(Study).where(Study.openalex_id == oid))
    return await s.scalar(select(Study).where(Study.doi == doi))


async def _upsert(s, w: dict, used: bool = True):
    """Studie ins Archiv schreiben bzw. Metadaten auffrischen (Volltext bleibt)."""
    from app.db.models import Study

    oid = _short_id(w).upper()
    doi = (w.get("doi") or "").split("doi.org/")[-1].lower() or None
    row = await _find(s, oid, None) or (await _find(s, None, doi) if doi else None)
    meta = summarize(w, abstract_chars=0)
    meta.pop("abstract", None)
    meta["oa_candidates"] = _oa_candidates(w)
    meta["pmcid"] = (w.get("ids") or {}).get("pmcid")
    meta["references"] = w.get("referenced_works_count")
    if row is None:
        row = Study(openalex_id=oid, use_count=1 if used else 0)
        s.add(row)
    elif used:
        row.use_count += 1
    row.doi, row.title, row.year, row.meta = doi, w.get("title"), w.get("publication_year"), meta
    row.abstract = abstract(w.get("abstract_inverted_index")) or row.abstract
    if used:
        row.last_used_at = datetime.now(UTC)
    await s.flush()
    return row


def _save_file(row, data: bytes | None, kind: str) -> None:
    if not data:
        return
    ext = "pdf" if data[:5] == b"%PDF-" else {"html": "html", "europepmc": "xml"}.get(kind)
    if not ext or not data:
        return
    STUDY_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{row.openalex_id or row.id}.{ext}"
    (STUDY_DIR / name).write_bytes(data)
    row.file_path, row.file_bytes = f"studies/{name}", len(data)


async def _acquire(s, row) -> None:
    """Volltext beschaffen und im Archiv ablegen (Text + Originaldatei)."""
    meta = row.meta or {}
    tried: list[str] = []
    found: tuple[str, str, str, bytes | None] | None = None  # Text, Art, URL, Daten
    if pmcid := meta.get("pmcid"):
        try:
            text, xml = await _europepmc(pmcid)
            if text:
                found = (text, "europepmc", f"https://europepmc.org/article/PMC/{pmcid.rsplit('/', 1)[-1].removeprefix('PMC')}", xml)
        except httpx.HTTPError as e:
            log.info("Europe PMC %s: %s", pmcid, type(e).__name__)
        if not found:
            tried.append("Europe PMC: nicht verfügbar")
    extra: list[str] = []
    if not found:
        try:
            text, link, extra = await _core(row.doi, None if row.doi else row.title)
            if text:
                data = None
                # Originaldatei fürs Archiv über die downloadUrl der Quelle (nie den CORE-Dateiserver direkt abgreifen)
                for u in [x for x in extra if "core.ac.uk" not in (urlparse(x).hostname or "")][:1]:
                    try:
                        _t, kind, data = await _fulltext(u)
                        data = data if kind == "pdf" else None
                    except Exception:  # noqa: BLE001 – Datei ist optional, Text liegt vor
                        data = None
                found = (text, "core", link or "", data)
            else:
                tried.append("CORE: kein Volltext")
        except (httpx.HTTPError, StudyError) as e:
            tried.append(f"CORE: {e if isinstance(e, StudyError) else type(e).__name__}")
    if not found:
        extra = [x for x in extra if "core.ac.uk" not in (urlparse(x).hostname or "")]
        urls = list(dict.fromkeys(extra + list(meta.get("oa_candidates") or [])))[:5]
        for url in urls:
            try:
                text, kind, data = await _fulltext(url)
            except Exception as e:  # noqa: BLE001 – Netzfehler (httpx/curl_cffi) nur melden
                text, kind, data = "", f"Abruf fehlgeschlagen ({type(e).__name__})", None
            if text:
                found = (text, kind, url, data)
                break
            tried.append(f"{urlparse(url).hostname}: {kind}")
    row.fulltext_at = datetime.now(UTC)
    if found:
        text, kind, url, data = found
        row.fulltext, row.fulltext_source, row.fulltext_url, row.fulltext_status = text, kind, url, "ok"
        _save_file(row, data, kind)
    else:
        row.fulltext_status = "kein frei zugänglicher Volltext" if not tried else "Volltext nicht abrufbar (" + "; ".join(tried) + ")"


async def get(s, study_id: str, *, fulltext: bool = False, max_chars: int = 12000, offset: int = 0) -> dict:
    path, oid, doi = _normalize(study_id)
    row = await _find(s, oid, doi)
    if row is None or not row.meta:
        w = await _get(f"/works/{path}", {"select": FIELDS})
        row = await _upsert(s, w)
    else:
        row.use_count += 1
        row.last_used_at = datetime.now(UTC)
    if fulltext and not row.fulltext and (row.fulltext_at is None or datetime.now(UTC) - row.fulltext_at > RETRY_AFTER):
        await _acquire(s, row)
    await s.commit()
    out = {k: v for k, v in (row.meta or {}).items() if k not in ("oa_candidates", "pmcid")}
    out["abstract"] = row.abstract or ""
    out["archived"] = True
    if fulltext:
        if row.fulltext:
            chunk = row.fulltext[offset: offset + max_chars]
            out.update(fulltext=chunk, fulltext_source=row.fulltext_source, fulltext_url=row.fulltext_url,
                       fulltext_chars=len(row.fulltext), fulltext_offset=offset)
            if offset + max_chars < len(row.fulltext):
                out["fulltext_next_offset"] = offset + max_chars
        else:
            out["fulltext_status"] = row.fulltext_status
    return out

"""Wissenschaftliche Studien für den Recherche-Assistenten (OpenAlex, kostenlos).

OpenAlex indexiert rund 250 Mio. Arbeiten (Zeitschriftenartikel, Preprints, Reviews, Berichte) mit
Metadaten, die für eine neutrale Einordnung wichtig sind: Studiendesign, Peer-Review-Status (Preprint
oder Zeitschrift), Zitationen im Fachvergleich, Rückzüge, Geldgeber, Open-Access-Volltexte.

Ohne API-Key teilt sich der Server ein kleines Tagesbudget (≈ 100 Suchen); mit kostenlosem Key
(OPENALEX_API_KEY in deploy/.env) etwa zehnmal so viel. Volltexte werden nur von Open-Access-Quellen
geladen (HTML per trafilatura, PDF per pypdf), mit Größen- und Adressprüfung.
"""
from __future__ import annotations

import io
import ipaddress
import logging
import os
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

API = "https://api.openalex.org"
UA = "Parallax/1.0 (private news reader)"
MAX_DOWNLOAD = 25 * 1024 * 1024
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
        "study_design": [d["display_name"] for d in (w.get("study_designs") or [])],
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


async def search(
    query: str, *, from_year: int | None = None, to_year: int | None = None, kind: str = "all",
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
    return {
        "total": (d.get("meta") or {}).get("count"),
        "studies": [summarize(w) for w in d.get("results", [])],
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


async def _fulltext(url: str, max_chars: int) -> tuple[str, str]:
    """Open-Access-Volltext laden; liefert (Text, Art) oder ("", Grund)."""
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
                return "", "Adresse nicht erlaubt"
            r = await c.get(url, allow_redirects=False, stream=True)
            try:
                loc = r.headers.get("location")
                if 300 <= r.status_code < 400 and loc:
                    url = urljoin(url, loc)
                    continue
                if r.status_code >= 400:
                    return "", f"HTTP {r.status_code}"
                ctype = r.headers.get("content-type", "")
                async for chunk in r.aiter_content():
                    buf += chunk
                    if len(buf) > MAX_DOWNLOAD:
                        return "", "Datei zu groß"
                if r.status_code != 200 and len(buf) < 20000:
                    return "", "Bot-Schutz der Website"  # z. B. 203 mit Prüfseite
                break
            finally:
                await r.aclose()
        else:
            return "", "zu viele Weiterleitungen"
    data = bytes(buf)
    if "pdf" in ctype or data[:5] == b"%PDF-":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            parts, n = [], 0
            for page in reader.pages:
                t = page.extract_text() or ""
                parts.append(t)
                n += len(t)
                if n >= max_chars:
                    break
            return "\n".join(parts)[:max_chars], "pdf"
        except Exception as e:  # noqa: BLE001 – kaputte PDFs sind häufig
            return "", f"PDF nicht lesbar ({type(e).__name__})"
    import trafilatura

    text = trafilatura.extract(data.decode(errors="replace"), include_comments=False, favor_recall=True) or ""
    if len(text) < 3000 and any(m in text.lower() for m in BOT_MARKERS):
        return "", "Bot-Schutz der Website"
    return text[:max_chars], "html" if text else "kein Text gefunden"


BOT_MARKERS = ("not a bot", "anubis", "captcha", "just a moment", "verify you are human", "access denied", "enable javascript", "checking your browser", "are you a robot", "preparing to download")


async def _europepmc(pmcid: str, max_chars: int) -> str:
    """Volltext über die offene Europe-PMC-Schnittstelle (Biomedizin/Lebenswissenschaften)."""
    import re

    pid = pmcid.rsplit("/", 1)[-1]
    if not pid.upper().startswith("PMC"):
        pid = "PMC" + pid
    async with httpx.AsyncClient(timeout=httpx.Timeout(10, read=60), headers={"User-Agent": UA}) as c:
        r = await c.get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pid}/fullTextXML")
    if r.status_code != 200:
        return ""
    parts = re.findall(r"<abstract\b.*?</abstract>|<body\b.*?</body>", r.text, flags=re.S)
    xml = re.sub(r"<(ref-list|table-wrap|fig)\b.*?</\1>", " ", "\n".join(parts) or r.text, flags=re.S)
    xml = re.sub(r"</(p|title|sec)>", "\n", xml)
    text = re.sub(r"<[^>]+>", " ", xml)
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
    return text[:max_chars]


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


async def get(study_id: str, *, fulltext: bool = False, max_chars: int = 12000) -> dict:
    sid = study_id.strip()
    if sid.lower().startswith(("10.", "doi:", "https://doi.org/")):
        sid = "doi:" + sid.split("doi.org/")[-1].removeprefix("doi:")
    elif "openalex.org/" in sid:
        sid = sid.rsplit("/", 1)[-1]
    w = await _get(f"/works/{sid}", {"select": FIELDS})
    out = summarize(w, abstract_chars=4000)
    out["references"] = w.get("referenced_works_count")
    if fulltext:
        tried = []
        if pmcid := (w.get("ids") or {}).get("pmcid"):
            try:
                if text := await _europepmc(pmcid, max_chars):
                    out["fulltext"], out["fulltext_status"], out["fulltext_url"] = text, "europepmc", f"https://europepmc.org/article/PMC/{pmcid.rsplit('/', 1)[-1]}"
                    out["fulltext_truncated"] = len(text) >= max_chars
                    return out
            except httpx.HTTPError as e:
                log.info("Europe PMC %s: %s", pmcid, type(e).__name__)
            tried.append("Europe PMC: nicht verfügbar")
        for url in _oa_candidates(w):
            try:
                text, kind = await _fulltext(url, max_chars)
            except Exception as e:  # noqa: BLE001 – Netzfehler (httpx/curl_cffi) nur melden
                text, kind = "", f"Abruf fehlgeschlagen ({type(e).__name__})"
            if text:
                out["fulltext"], out["fulltext_status"], out["fulltext_url"] = text, kind, url
                out["fulltext_truncated"] = len(text) >= max_chars
                break
            tried.append(f"{urlparse(url).hostname}: {kind}")
        else:
            out["fulltext_status"] = "kein frei zugänglicher Volltext" if not tried else "Volltext nicht abrufbar (" + "; ".join(tried) + ")"
    return out

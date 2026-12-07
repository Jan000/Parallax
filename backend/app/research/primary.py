"""Primärquellen und Faktenchecks für den Recherche-Assistenten (alle kostenlos).

- abgeordnetenwatch.de (CC0): namentliche Abstimmungen in Bundestag, Landtagen und EU-Parlament mit
  Stimmverhalten je Fraktion; Profile von Abgeordneten (Mandate, Nebentätigkeiten).
- Eurostat: amtliche EU-Statistiken (Inhaltsverzeichnis durchsuchen, Datensätze gefiltert abrufen).
- Destatis/GENESIS: Tabellen finden (Gastzugang); Daten nur mit eigenem Konto (DESTATIS_USER/DESTATIS_PASSWORD).
- Bundestag DIP: Drucksachen/Plenarprotokolle/Vorgänge, nur mit eigenem Schlüssel (DIP_API_KEY).
- Faktenchecks: eigene Datenbank (Faktenfinder, Faktenfuchs u. a.), Correctiv und Mimikama (WordPress-Suche),
  optional Google Fact Check Tools (GOOGLE_FACTCHECK_API_KEY).
- Wikipedia: Hintergrund (Tertiärquelle, als solche kennzeichnen).
"""
from __future__ import annotations

import asyncio
import collections
import html
import logging
import os
import re
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

UA = {"User-Agent": "Parallax/1.0 (private news reader)"}
AW = "https://www.abgeordnetenwatch.de/api/v2/"
VOTE_LABEL = {"yes": "ja", "no": "nein", "abstain": "enthalten", "no_show": "nicht abgegeben"}


class SourceError(Exception):
    pass


def _strip(h: str | None, n: int = 600) -> str:
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h or "")).replace("\xad", "")).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " …"


async def _json(c: httpx.AsyncClient, url: str, **params) -> Any:
    r = await c.get(url, params={k: v for k, v in params.items() if v is not None})
    if r.status_code >= 400:
        raise SourceError(f"{httpx.URL(url).host}: HTTP {r.status_code}")
    return r.json()


def _aw_url(u: str | None) -> str | None:
    """abgeordnetenwatch liefert Profil-Links mit API-Host; die Website liegt unter www."""
    return u.replace("://api.abgeordnetenwatch.de/", "://www.abgeordnetenwatch.de/") if u else u


def _client(timeout: float = 40) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=UA)


# ---------------------------------------------------------------- abgeordnetenwatch
async def votes(query: str, parliament: str | None = None, limit: int = 5) -> dict:
    """Namentliche Abstimmungen zum Stichwort, mit Ergebnis je Fraktion."""
    async with _client(60) as c:
        d = await _json(c, AW + "polls", **{"label[cn]": query, "range_end": 40, "sort_by": "field_poll_date", "sort_direction": "desc"})
        polls = d.get("data", [])
        if parliament:
            p = parliament.lower()
            polls = [x for x in polls if p in (x.get("field_legislature") or {}).get("label", "").lower()]
        polls = polls[:limit]

        async def one(p: dict) -> dict:
            v = await _json(c, AW + "votes", poll=p["id"], range_end=1000)
            by: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
            for x in v.get("data", []):
                frac = re.sub(r"\s*\(.*\)$", "", (x.get("fraction") or {}).get("label", "ohne Fraktion")).replace("\xad", "")
                by[frac][VOTE_LABEL.get(x.get("vote"), x.get("vote"))] += 1
            return {
                "id": p["id"], "date": p.get("field_poll_date"), "parliament": (p.get("field_legislature") or {}).get("label"),
                "title": (p.get("label") or "").replace("\xad", ""), "accepted": p.get("field_accepted"), "summary": _strip(p.get("field_intro"), 700),
                "url": _aw_url(p.get("abgeordnetenwatch_url")), "by_fraction": {k: dict(c_) for k, c_ in sorted(by.items())},
                "note": "Ergebnis je Fraktion bezieht sich bei EU-Abstimmungen nur auf deutsche Abgeordnete." if "EU" in ((p.get("field_legislature") or {}).get("label") or "") else None,
            }

        out = await asyncio.gather(*(one(p) for p in polls), return_exceptions=True)
    return {"total": (d.get("meta") or {}).get("result", {}).get("total"), "polls": [o for o in out if isinstance(o, dict)],
            "source": "abgeordnetenwatch.de (namentliche Abstimmungen)"}


async def politician(name: str) -> dict:
    """Profil einer/eines Abgeordneten: Partei, Mandate, Nebentätigkeiten (abgeordnetenwatch)."""
    async with _client(60) as c:
        d = await _json(c, AW + "politicians", **{"label[cn]": name, "range_end": 5})
        if not d.get("data"):
            return {"error": "Keine Person gefunden"}
        p = d["data"][0]
        mand = await _json(c, AW + "candidacies-mandates", politician=p["id"], range_end=20, sort_by="id", sort_direction="desc")
        mandates = [{"label": m.get("label"), "type": m.get("type"), "start": m.get("start_date"), "end": m.get("end_date"),
                     "fraction": ((m.get("fraction_membership") or [{}])[0].get("fraction") or {}).get("label") if m.get("fraction_membership") else None}
                    for m in mand.get("data", [])]
        side = []
        ids = [m["id"] for m in mand.get("data", []) if m.get("type") == "mandate"][:3]
        for mid in ids:
            s = await _json(c, AW + "sidejobs", mandates=mid, range_end=30)
            side += [{"label": x.get("label"), "organization": (x.get("sidejob_organization") or {}).get("label"), "income_level": x.get("income_level"),
                      "interval": x.get("interval"), "created": x.get("created")} for x in s.get("data", [])]
    return {
        "name": p.get("label"), "party": (p.get("party") or {}).get("label"), "born": p.get("year_of_birth"), "occupation": p.get("occupation"),
        "education": p.get("education"), "url": _aw_url(p.get("abgeordnetenwatch_url")), "other_matches": [x.get("label") for x in d["data"][1:]],
        "mandates": mandates, "sidejobs": side[:25], "source": "abgeordnetenwatch.de",
    }


# ---------------------------------------------------------------- Faktenchecks
FACTCHECK_URLS = ("/faktenfinder/", "faktenfuchs", "correctiv.org/faktencheck", "mimikama.org", "dpa-factchecking", "/faktencheck")


async def factchecks(s, query: str, limit: int = 10) -> dict:
    from sqlalchemy import func, or_, select

    from app.db.models import Article, Source

    tsq = func.websearch_to_tsquery("simple", query)
    rows = (await s.execute(
        select(Article, Source.name).join(Source, Source.id == Article.source_id)
        .where(Article.tsv.op("@@")(tsq), or_(*[Article.url_canonical.ilike(f"%{p}%") for p in FACTCHECK_URLS]))
        .order_by(Article.published_at.desc().nulls_last()).limit(limit)
    )).all()
    out = [{"checker": name, "title": a.title, "date": a.published_at, "url": a.url_canonical, "excerpt": (a.lead or "")[:300], "article_id": a.id}
           for a, name in rows]

    async def wp(name: str, base: str, must: str | None) -> list[dict]:
        try:
            async with _client(25) as c:
                d = await _json(c, base, search=query, per_page=10, _fields="title,link,date,excerpt")
            return [{"checker": name, "title": _strip(x["title"]["rendered"], 200), "date": x.get("date"), "url": x.get("link"),
                     "excerpt": _strip((x.get("excerpt") or {}).get("rendered"), 300)} for x in d if not must or must in x.get("link", "")][:5]
        except Exception as e:  # noqa: BLE001 – ein ausgefallener Anbieter soll die Suche nicht abbrechen
            log.info("factcheck %s: %s", name, type(e).__name__)
            return []

    async def google() -> list[dict]:
        key = os.environ.get("GOOGLE_FACTCHECK_API_KEY")
        if not key:
            return []
        try:
            async with _client(25) as c:
                d = await _json(c, "https://factchecktools.googleapis.com/v1alpha1/claims:search", query=query, languageCode="de", pageSize=10, key=key)
            res = []
            for cl in d.get("claims", []):
                for rv in cl.get("claimReview", [])[:1]:
                    res.append({"checker": (rv.get("publisher") or {}).get("name"), "claim": cl.get("text"), "claimant": cl.get("claimant"),
                                "rating": _strip(rv.get("textualRating"), 400), "title": rv.get("title"), "date": rv.get("reviewDate"), "url": rv.get("url")})
            return res
        except Exception as e:  # noqa: BLE001
            log.info("factcheck google: %s", type(e).__name__)
            return []

    extra = await asyncio.gather(
        wp("CORRECTIV", "https://correctiv.org/wp-json/wp/v2/posts", "/faktencheck/"),
        wp("Mimikama", "https://www.mimikama.org/wp-json/wp/v2/posts", None),
        google(),
    )
    seen = {x["url"] for x in out}
    for lst in extra:
        for x in lst:
            if x.get("url") not in seen:
                out.append(x)
                seen.add(x.get("url"))
    return {"factchecks": out, "hint": "Faktenchecks sind eine Quelle unter mehreren: Prüfer und Datum nennen; ältere Checks können überholt sein."}


# ---------------------------------------------------------------- Wikipedia
async def wikipedia(query: str, lang: str = "de", chars: int = 4000) -> dict:
    api = f"https://{lang}.wikipedia.org/w/api.php"
    async with _client(30) as c:
        sr = await _json(c, api, action="query", list="search", srsearch=query, srlimit=3, format="json")
        hits = (sr.get("query") or {}).get("search") or []
        if not hits:
            return {"error": "Kein Wikipedia-Artikel gefunden"}
        title = hits[0]["title"]
        d = await _json(c, api, action="query", prop="extracts|info", explaintext=1, exsectionformat="plain", titles=title,
                        redirects=1, inprop="url", format="json")
    page = next(iter(((d.get("query") or {}).get("pages") or {}).values()), {})
    text = page.get("extract") or ""
    return {"title": page.get("title"), "url": page.get("fullurl"), "text": text[:chars], "truncated": len(text) > chars,
            "other_matches": [h["title"] for h in hits[1:]],
            "hint": "Wikipedia ist eine Tertiärquelle: für Hintergrund und Begriffe, nicht als Beleg für strittige Aussagen."}


# ---------------------------------------------------------------- Satellitenkatalog (CelesTrak SATCAT)
CELESTRAK = "https://celestrak.org/satcat/records.php"
_SAT_TYPES = {"PAY": "Nutzlast", "R/B": "Raketenstufe", "DEB": "Trümmerteil", "UNK": "unbekannt"}


async def satellite(query: str, limit: int = 8) -> dict:
    """Satellitenkatalog: Start, Betreiberland, Wiedereintritt (Absturz) und Bahnhöhe. Name oder NORAD-Nummer."""
    q = query.strip()
    params = {"CATNR": q} if q.isdigit() else {"NAME": q}
    async with _client(30) as c:
        r = await c.get(CELESTRAK, params={**params, "FORMAT": "json"})
    if r.status_code >= 400:
        raise SourceError(f"celestrak.org: HTTP {r.status_code}")
    rows = r.json() if r.text.strip().startswith("[") else []
    if not rows:
        return {"error": f"Kein Objekt „{q}“ im Satellitenkatalog", "hint": "Anderen Namen (z. B. englische Schreibweise) oder die NORAD-Nummer versuchen."}
    # Nutzlasten zuerst, Trümmer zuletzt
    rows.sort(key=lambda x: (x.get("OBJECT_TYPE") != "PAY", x.get("OBJECT_TYPE") == "DEB", x.get("OBJECT_NAME") or ""))
    out = []
    for x in rows[:limit]:
        n = x.get("NORAD_CAT_ID")
        out.append({
            "name": x.get("OBJECT_NAME"), "norad_id": n, "intl_id": x.get("OBJECT_ID"), "type": _SAT_TYPES.get(x.get("OBJECT_TYPE"), x.get("OBJECT_TYPE")),
            "owner": x.get("OWNER"), "launch_date": x.get("LAUNCH_DATE"), "decay_date": x.get("DECAY_DATE") or None,
            "apogee_km": x.get("APOGEE"), "perigee_km": x.get("PERIGEE"),
            "url": f"https://celestrak.org/satcat/table-satcat.php?CATNR={n}" if n else None,
        })
    return {
        "objects": out, "total": len(rows), "source": "CelesTrak SATCAT (aus Daten des US Space Force 18th SDS)",
        "hint": "decay_date = Wiedereintritt (Absturz). Leer heißt: laut Katalog noch im Orbit – der Katalog trägt Wiedereintritte "
                "oft erst Tage später nach. Apogäum/Perigäum in km sind der Stand der letzten Bahndaten; sehr niedrige Werte "
                "(unter etwa 200 km) deuten auf einen nahen Wiedereintritt hin.",
    }


# ---------------------------------------------------------------- Eurostat
_TOC: dict[str, Any] = {"at": 0.0, "rows": []}
ES = "https://ec.europa.eu/eurostat/api/dissemination/"


async def _toc() -> list[tuple[str, str, str, str]]:
    if time.time() - _TOC["at"] > 86400 or not _TOC["rows"]:
        async with _client(120) as c:
            r = await c.get(ES + "catalogue/toc/txt", params={"lang": "de"})
        rows = []
        for line in r.text.splitlines()[1:]:
            f = [x.strip().strip('"').strip() for x in line.split("\t")]
            if len(f) >= 7 and f[2] in ("dataset", "table"):
                rows.append((f[1], f[0], f[5], f[6]))  # Code, Titel, Beginn, Ende
        _TOC.update(at=time.time(), rows=rows)
    return _TOC["rows"]


async def eurostat_search(query: str, limit: int = 12) -> dict:
    words = [w.lower() for w in re.findall(r"\w{3,}", query)]
    scored = []
    for code, title, start, end in await _toc():
        t = title.lower()
        n = sum(w in t for w in words)
        if n:
            scored.append((n, end, code, title, start))
    scored.sort(key=lambda x: x[1][:4], reverse=True)  # aktuellere Daten zuerst …
    scored.sort(key=lambda x: -x[0])  # … innerhalb gleicher Trefferzahl (stabile Sortierung)
    return {"datasets": [{"code": c, "title": t, "from": s, "to": e} for _n, e, c, t, s in scored[:limit]],
            "hint": "Daten mit eurostat_data(code, filters) abrufen; ohne Filter zuerst die Dimensionen ansehen."}


async def eurostat_data(code: str, filters: dict[str, list[str]] | None = None, since: str | None = None, last: int | None = None,
                        rank: bool = False) -> dict:
    params: list[tuple[str, str]] = [("lang", "de")]
    for dim, vals in (filters or {}).items():
        for v in vals:
            params.append((dim, v))
    if since:
        params.append(("sinceTimePeriod", since))
    elif last or not filters:
        params.append(("lastTimePeriod", str(last or 3)))
    async with _client(90) as c:
        r = await c.get(ES + f"statistics/1.0/data/{code}", params=params)
    if r.status_code >= 400:
        raise SourceError(f"Eurostat: HTTP {r.status_code} {_strip(r.text, 200)}")
    d = r.json()
    dims = d["id"]
    sizes = d["size"]
    cats = {k: d["dimension"][k]["category"] for k in dims}
    idx = {k: sorted(cats[k]["index"].items(), key=lambda kv: kv[1]) for k in dims}
    labels = {k: cats[k].get("label", {}) for k in dims}
    values = d.get("value", {})
    out_dims = {k: {code_: labels[k].get(code_, code_) for code_, _ in idx[k][:60]} for k in dims}
    if len(values) > 400:
        return {"title": d.get("label"), "too_many_values": len(values), "dimensions": out_dims,
                "hint": "Zu viele Werte: mit filters eingrenzen (z. B. {'geo': ['DE','EU27_2020']}) und/oder since setzen."}
    rows = []
    strides = [1] * len(dims)
    for i in range(len(dims) - 2, -1, -1):
        strides[i] = strides[i + 1] * sizes[i + 1]
    for k_, val in values.items():
        k = int(k_)
        row = {}
        for i, dim in enumerate(dims):
            pos = (k // strides[i]) % sizes[i]
            c_ = idx[dim][pos][0]
            if sizes[i] > 1 or dim in ("geo", "time"):
                row[dim] = labels[dim].get(c_, c_) if dim != "time" else c_
        row["value"] = val
        rows.append(row)
    if rank:  # Rangliste: höchste Werte zuerst, mit Platz
        rows.sort(key=lambda r: -(r["value"] if isinstance(r["value"], (int, float)) else float("-inf")))
        for i, r in enumerate(rows, 1):
            r["rank"] = i
    fixed = {dim: labels[dim].get(idx[dim][0][0], idx[dim][0][0]) for i, dim in enumerate(dims) if sizes[i] == 1 and dim not in ("geo", "time")}
    return {"title": d.get("label"), "updated": d.get("updated"), "fixed": fixed, "rows": rows,
            "url": f"https://ec.europa.eu/eurostat/databrowser/view/{code}/default/table?lang=de", "source": "Eurostat"}


# ---------------------------------------------------------------- Destatis (GENESIS)
GENESIS = "https://genesis.destatis.de/genesisWS/rest/2020/"


def _genesis_auth() -> tuple[dict, bool]:
    user, pw = os.environ.get("DESTATIS_USER"), os.environ.get("DESTATIS_PASSWORD")
    return ({"username": user, "password": pw} if user and pw else {"username": "GAST", "password": "GAST"}), bool(user and pw)


# Themen, die GENESIS über die Stichwortsuche schlecht findet (Suchwort → Statistik-Code als Zusatzsuche)
DESTATIS_THEMES = {"suizid": "23211", "selbsttoetung": "23211", "todesursache": "23211", "sterbefaelle": "12613", "gestorbene": "12613"}


async def destatis_search(query: str, limit: int = 10) -> dict:
    """GENESIS-Tabellensuche. Die Suche verknüpft Wörter streng; findet sie nichts, wird mit Einzelwörtern (und bekannten
    Statistik-Codes zum Thema) erneut gesucht."""
    auth, own = _genesis_auth()
    term = query.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))  # GENESIS findet Umlaute nicht
    words = [w for w in re.findall(r"\w+", term) if len(w) >= 4 and w.lower() not in ("nach", "deutschland", "jahre", "anteil")]
    extra = list(dict.fromkeys(code for w in words for k, code in DESTATIS_THEMES.items() if w.lower().startswith(k[:6])))
    tables: dict[str, dict] = {}
    # gestuft: ganze Anfrage → bekannte Codes zum Thema → höchstens drei Einzelwörter; Schluss nach der ersten Stufe mit Treffern
    stages = [[term], extra, words[:3] if len(words) > 1 else []]
    async with _client(60) as c:
        for stage in stages:
            for t in stage:
                r = await c.post(GENESIS + "find/find", data={"term": t, "category": "tables", "pagelength": str(limit), "language": "de"}, headers={**UA, **auth})
                for x in r.json().get("Tables") or []:
                    tables.setdefault(x["Code"], {"code": x["Code"], "title": re.sub(r"\s+", " ", x["Content"]), "time": x.get("Time")})
            if tables:
                break
    hint = None if own else "Tabellenwerte nur mit Destatis-Konto (DESTATIS_USER/PASSWORD) abrufbar; Tabelle sonst verlinken."
    if not tables:
        hint = "Keine Tabelle gefunden. GENESIS sucht nach einzelnen Stichwörtern oder Statistik-Codes (z. B. „Gestorbene“, „23211“)."
    return {"tables": list(tables.values())[: 2 * limit], "data_access": own, "hint": hint}


async def destatis_table(code: str, startyear: str | None = None, max_lines: int = 120) -> dict:
    auth, own = _genesis_auth()
    url = f"https://www-genesis.destatis.de/datenbank/online/statistic/{code.split('-')[0]}/table/{code}"
    if not own:
        return {"error": "Für Tabellenwerte ist ein (kostenloses) Destatis-Konto nötig.", "url": url}
    async with _client(120) as c:
        r = await c.post(GENESIS + "data/tablefile", data={"name": code, "area": "all", "format": "csv", "compress": "false", "language": "de",
                                                            **({"startyear": startyear} if startyear else {})}, headers={**UA, **auth})
    if r.status_code >= 400 or "json" in r.headers.get("content-type", ""):
        raise SourceError(f"Destatis: {_strip(r.text, 200)}")
    return {"code": code, "url": url, **_genesis_csv(r.content, max_lines), "source": "Statistisches Bundesamt (Destatis), GENESIS-Online"}


def _genesis_csv(raw: bytes, max_lines: int) -> dict:
    """GENESIS-Tabelle („csv“, ggf. als ZIP) – Kopf mit eindeutigen Spaltennamen bleibt, bei Kürzung die neuesten Zeilen;
    leere Jahreszellen werden aufgefüllt, damit gekürzte Zeilen ihr Jahr behalten."""
    import io
    import zipfile

    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        raw = z.read(z.namelist()[0])
    lines = raw.decode("utf-8-sig", "replace").replace("\r", "").split("\n")
    foot = next((i for i, ln in enumerate(lines) if ln.startswith("___")), len(lines))
    body, notes = lines[:foot], [ln for ln in lines[foot + 1:foot + 8] if ln.strip()]
    start = next((i for i, ln in enumerate(body) if re.match(r"^\d", ln)), min(8, len(body)))  # erste Zeile mit Jahr/Stichtag
    # Zeilen ohne Werte („...“ = noch nicht veröffentlicht) weglassen
    head, data = body[:start], [ln for ln in body[start:] if ln.strip() and not all(c.strip() in ("...", ".", "") for c in ln.split(";")[2:] or ln.split(";")[1:])]
    carry, filled = "", []
    for ln in data:
        first, _, rest = ln.partition(";")
        carry = first or carry
        filled.append(f"{carry};{rest}" if not first and carry else ln)
    return {"header": head, "rows": filled[-max_lines:], "total_rows": len(filled), "truncated": len(filled) > max_lines, "notes": notes}


# ---------------------------------------------------------------- Bundestag DIP
DIP = "https://search.dip.bundestag.de/api/v1/"


async def dip_search(query: str, kind: str = "drucksache", limit: int = 10) -> dict:
    key = os.environ.get("DIP_API_KEY")
    if not key:
        return {"error": "Bundestag-Dokumente (DIP) sind noch nicht freigeschaltet: Es fehlt ein DIP_API_KEY."}
    async with _client(60) as c:
        r = await c.get(DIP + kind, params={"f.titel": query, "format": "json"}, headers={**UA, "Authorization": f"ApiKey {key}"})
    if r.status_code >= 400:
        raise SourceError(f"DIP: HTTP {r.status_code}")
    docs = r.json().get("documents", [])[:limit]
    return {"documents": [{"id": x.get("id"), "type": x.get("drucksachetyp") or x.get("vorgangstyp") or x.get("typ"), "title": " ".join((x.get("titel") or "").split()),
                           "date": x.get("datum"), "number": x.get("dokumentnummer"), "pdf": (x.get("fundstelle") or {}).get("pdf_url"),
                           "initiative": x.get("urheber") or x.get("initiative")} for x in docs], "source": "Deutscher Bundestag, DIP"}

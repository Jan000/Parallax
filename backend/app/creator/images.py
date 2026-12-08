"""Frei nutzbare Bilder für Creator-Videos (Fotos von Personen, Orten und Themen) mit Urheber und Lizenz.

Quellen:
- Personen: Wikidata (Eigenschaft P18 „Bild“) → Datei auf Wikimedia Commons. Für Personen wird immer dieses
  Standardbild genommen, nie ein Suchtreffer: so werden alle gleich behandelt (keine ausgesuchten unvorteilhaften Fotos).
- Themen und Orte: Suche auf Wikimedia Commons (Dateien), optional Pexels (PEXELS_API_KEY, Pexels-Lizenz).
  Suchtreffer prüft ein kleines Bildmodell (`choose`): passt das Bild sachlich zur Beschriftung, ist es neutral?

Nur Lizenzen, die Bearbeitung (Ausschnitt, Farbe, Bewegung) und kommerzielle Nutzung erlauben: gemeinfrei/CC0,
CC BY, CC BY-SA, Pexels-Lizenz. Urheber, Lizenz und Quellseite werden mitgespeichert und im Video (Bildnachweis
am Bild) sowie in der Beschreibung genannt. Dateien: /data/media/creator/img/<Schlüssel>.jpg (+ .json),
längste Seite höchstens MAX_SIDE Pixel.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import logging
import os
import re
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

log = logging.getLogger("parallax.creator.images")

IMG_DIR = Path("/data/media/creator/img")
MAX_SIDE = 1920
MIN_WIDTH = 900  # kleinere Bilder wirken im Video unscharf
UA = "Parallax/1.0 (selbst gehosteter Nachrichten-Aggregator; Bildnachweis je Bild)"
COMMONS = "https://commons.wikimedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"
PEXELS = "https://api.pexels.com/v1/search"
CHOOSE_MODEL = "claude-haiku-5-5"
# Dateinamen, die keine Fotos sind (Karten/Diagramme zeichnet das Video selbst, Logos/Wappen wären Werbung bzw. Symbolik)
_NOT_PHOTO = re.compile(r"\b(logo|wappen|coat of arms|flag|flagge|map|karte|diagram|diagramm|chart|grafik|plakat|poster|"
                        r"signature|unterschrift|icon|symbol|stamp|briefmarke|screenshot|cartoon|karikatur)\b", re.I)


# ---------------------------------------------------------------- Lizenzen
def license_ok(short: str | None) -> str | None:
    """Lizenzkürzel von Commons → einheitliche Anzeige, oder None, wenn die Lizenz nicht erlaubt ist (NC, ND, Fair Use …)."""
    s = re.sub(r"\s+", " ", (short or "").strip())
    low = s.lower()
    if not s or re.search(r"\b(nc|nd)\b|non-?commercial|no-?deriv|fair use|copyrighted|all rights", low):
        return None
    if low in ("cc0", "cc0 1.0") or low.startswith(("public domain", "pd-", "pd ")) or low in ("pd", "no restrictions"):
        return "gemeinfrei" if not low.startswith("cc0") else "CC0"
    m = re.match(r"^cc[ -]by(-sa)?[ -]?(\d\.\d)?", low)
    if m:
        return f"CC BY{'-SA' if m.group(1) else ''}" + (f" {m.group(2)}" if m.group(2) else "")
    return None


def _plain(s: str | None) -> str:
    """HTML aus den Commons-Metadaten (Urheber mit Links) → schlichter Text."""
    t = re.sub(r"<[^>]+>", " ", s or "")
    t = html.unescape(re.sub(r"\s+", " ", t)).strip(" ,;")
    return t[:120]


def credit(img: dict) -> str:
    """Kurzer Bildnachweis für das Video, z. B. „Foto: Sandro Halank · CC BY-SA 4.0 · Wikimedia Commons“."""
    who = re.sub(r",?\s*(via\s+)?Wikimedia Commons\s*$", "", img.get("author") or "", flags=re.I).strip(" ,") or "unbekannt"
    prov = {"commons": "Wikimedia Commons", "pexels": "Pexels"}.get(img.get("provider", ""), img.get("provider", ""))
    lic = img.get("license") or ""
    if img.get("provider") == "pexels":
        return f"Foto: {who} · Pexels"
    return " · ".join(x for x in (f"Foto: {who}", lic, prov) if x)


def credit_line(img: dict) -> str:
    """Bildnachweis für die Videobeschreibung (mit Lizenz- und Quell-Link)."""
    parts = [img.get("title") or "Foto", img.get("author") or "unbekannt"]
    lic = img.get("license") or ("Pexels-Lizenz" if img.get("provider") == "pexels" else "")
    if lic:
        parts.append(lic + (f" ({img['license_url']})" if img.get("license_url") else ""))
    if img.get("page"):
        parts.append(img["page"])
    return " – ".join(parts)


# ---------------------------------------------------------------- Abfragen
def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": UA}, timeout=20, follow_redirects=True)


_WM_LOCK = asyncio.Lock()
_WM_LAST = [0.0]
WM_INTERVAL = 0.6  # Sekunden zwischen zwei Anfragen an Wikimedia (API-Etikette: nacheinander, nicht parallel)


async def _get(c: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    """GET mit Rücksicht auf Wikimedia: Anfragen nacheinander mit Mindestabstand, bei 429/503 warten (Retry-After) und
    höchstens dreimal wiederholen. Andere Hosts (Pexels) direkt."""
    if "wikimedia.org" not in url and "wikidata.org" not in url:
        return await c.get(url, **kw)
    loop = asyncio.get_running_loop()
    for attempt in range(4):
        async with _WM_LOCK:
            wait = _WM_LAST[0] + WM_INTERVAL - loop.time()
            if wait > 0:
                await asyncio.sleep(wait)
            r = await c.get(url, **kw)
            _WM_LAST[0] = loop.time()
            if r.status_code not in (429, 503) or attempt == 3:
                return r
            try:
                pause = min(30.0, float(r.headers.get("retry-after") or 0)) or 4.0 * (attempt + 1)
            except ValueError:
                pause = 4.0 * (attempt + 1)
            _WM_LAST[0] = loop.time() + pause  # alle weiteren Anfragen warten mit
    return r


def _author(meta: dict) -> str:
    a = _plain((meta.get("Artist") or {}).get("value")) or _plain((meta.get("Credit") or {}).get("value"))
    a = re.sub(r",?\s*(via\s+)?Wikimedia Commons\s*$", "", a, flags=re.I).strip(" ,")
    return re.sub(r"\s*\(talk\)|\s*\(Diskussion\)", "", a)


def _info_from_page(p: dict) -> dict | None:
    ii = (p.get("imageinfo") or [{}])[0]
    meta = ii.get("extmetadata") or {}
    lic = license_ok((meta.get("LicenseShortName") or {}).get("value"))
    if not lic or not ii.get("url"):
        return None
    title = p.get("title", "").removeprefix("File:").removeprefix("Datei:")
    return {"provider": "commons", "title": re.sub(r"\.(jpe?g|png|webp|tiff?)$", "", title, flags=re.I).replace("_", " "),
            "url": ii.get("thumburl") or ii["url"], "width": ii.get("width") or 0, "height": ii.get("height") or 0,
            "mime": ii.get("mime", ""), "license": lic, "license_url": (meta.get("LicenseUrl") or {}).get("value", ""),
            "author": _author(meta),
            "page": ii.get("descriptionurl", ""), "description": _plain((meta.get("ImageDescription") or {}).get("value"))[:200]}


async def commons_files(c: httpx.AsyncClient, files: list[str]) -> list[dict]:
    """Metadaten (Lizenz, Urheber, verkleinerte Fassung) zu Commons-Dateinamen."""
    if not files:
        return []
    r = await _get(c, COMMONS, params={"action": "query", "titles": "|".join(f"File:{f}" for f in files[:20]), "prop": "imageinfo",
                                     "iiprop": "url|size|mime|extmetadata", "iiurlwidth": MAX_SIDE, "format": "json"})
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages") or {}
    out = [_info_from_page(p) for p in pages.values()]
    return [x for x in out if x]


def _photo_ok(x: dict) -> bool:
    w, h = x.get("width") or 0, x.get("height") or 0
    return (x.get("mime") in ("image/jpeg", "image/png", "image/webp") and w >= MIN_WIDTH and h > 0 and 0.5 <= w / h <= 2.4
            and not _NOT_PHOTO.search(x.get("title", "")))


async def commons_search(c: httpx.AsyncClient, query: str, limit: int = 12) -> list[dict]:
    r = await _get(c, COMMONS, params={"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": f"{query} filetype:bitmap",
                                     "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": MAX_SIDE,
                                     "format": "json"})
    r.raise_for_status()
    pages = sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    return [x for p in pages if (x := _info_from_page(p)) and _photo_ok(x)]


async def pexels_search(c: httpx.AsyncClient, query: str, orientation: str, limit: int = 8) -> list[dict]:
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        return []
    r = await _get(c, PEXELS, params={"query": query, "per_page": limit, "orientation": orientation, "locale": "de-DE"},
                    headers={"Authorization": key})
    if r.status_code != 200:
        log.warning("pexels %s", r.status_code)
        return []
    out = []
    for p in r.json().get("photos") or []:
        src = p.get("src") or {}
        out.append({"provider": "pexels", "title": (p.get("alt") or query)[:120], "url": src.get("large2x") or src.get("original"),
                    "width": p.get("width") or 0, "height": p.get("height") or 0, "mime": "image/jpeg", "license": "Pexels-Lizenz",
                    "license_url": "https://www.pexels.com/de-de/lizenz/", "author": (p.get("photographer") or "")[:120],
                    "page": p.get("url", ""), "description": (p.get("alt") or "")[:200]})
    return out


def _norm(s: str) -> str:
    return re.sub(r"[^a-zäöüß ]", "", re.sub(r"\s+", " ", (s or "").lower())).strip()


def _same_person(asked: str, label: str) -> bool:
    """„Friedrich Merz“ ↔ „Friedrich Merz“; Nachname muss passen, Vornamen (falls genannt) ebenfalls."""
    a, b = _norm(asked).split(), _norm(label).split()
    if not a or not b or a[-1] != b[-1]:
        return False
    return all(w in b for w in a[:-1] if len(w) > 2)


async def wikidata_person(c: httpx.AsyncClient, name: str, hint: str = "") -> dict | None:
    """Person über Wikidata finden (Mensch, Name passt, hat ein Bild) → {qid, label, description, file}."""
    r = await _get(c, WIKIDATA, params={"action": "wbsearchentities", "search": name, "language": "de", "uselang": "de", "type": "item",
                                      "limit": 7, "format": "json"})
    r.raise_for_status()
    hits = [h for h in r.json().get("search") or [] if _same_person(name, h.get("label", ""))]
    if not hits:
        return None
    r = await _get(c, WIKIDATA, params={"action": "wbgetentities", "ids": "|".join(h["id"] for h in hits), "props": "claims|labels|descriptions",
                                      "languages": "de|en", "format": "json"})
    r.raise_for_status()
    ents = r.json().get("entities") or {}
    best, best_score = None, -1
    for rank, h in enumerate(hits):
        e = ents.get(h["id"]) or {}
        cl = e.get("claims") or {}
        human = any(((x.get("mainsnak") or {}).get("datavalue") or {}).get("value", {}).get("id") == "Q5" for x in cl.get("P31") or [])
        imgs = [((x.get("mainsnak") or {}).get("datavalue") or {}).get("value") for x in cl.get("P18") or [] if x.get("rank") != "deprecated"]
        imgs = [i for i in imgs if i]
        if not human or not imgs:
            continue
        desc = ((e.get("descriptions") or {}).get("de") or (e.get("descriptions") or {}).get("en") or {}).get("value", "")
        # Hinweis (Funktion/Partei aus dem Material) bevorzugt passende Beschreibung, sonst gilt die Reihenfolge der Suche
        score = 10 - rank + 5 * sum(1 for w in _norm(hint).split() if len(w) > 3 and w in _norm(desc))
        preferred = [((x.get("mainsnak") or {}).get("datavalue") or {}).get("value") for x in cl.get("P18") or [] if x.get("rank") == "preferred"]
        if score > best_score:
            best_score = score
            best = {"qid": h["id"], "label": h.get("label", ""), "description": desc, "file": (preferred or imgs)[-1]}
    return best


# ---------------------------------------------------------------- Speichern
def key_of(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:20]


def path_of(file: str) -> Path:
    return IMG_DIR / Path(file).name


async def store(c: httpx.AsyncClient, img: dict) -> dict | None:
    """Bild laden, auf MAX_SIDE verkleinern, als JPEG speichern → img mit „file“ (Dateiname) und Maßen."""
    from PIL import Image

    k = key_of(img["url"])
    dest = IMG_DIR / f"{k}.jpg"
    meta = IMG_DIR / f"{k}.json"
    if dest.exists() and meta.exists():
        return json.loads(meta.read_text())
    r = await _get(c, img["url"])
    if r.status_code != 200 or len(r.content) > 25_000_000:
        return None

    def convert() -> tuple[int, int]:
        im = Image.open(io.BytesIO(r.content))
        im.draft("RGB", (MAX_SIDE, MAX_SIDE))
        im = im.convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        IMG_DIR.mkdir(parents=True, exist_ok=True)
        im.save(dest, "JPEG", quality=88, optimize=True)
        return im.size

    try:
        w, h = await asyncio.to_thread(convert)
    except Exception:  # noqa: BLE001 – kaputte/unbekannte Datei: Bild entfällt
        log.warning("Bild %s nicht lesbar", img.get("page"))
        return None
    out = {k2: v for k2, v in img.items() if k2 not in ("mime",)} | {"file": dest.name, "width": w, "height": h}
    meta.write_text(json.dumps(out, ensure_ascii=False))
    return out


def preview_jpeg(file: str, side: int = 512) -> bytes | None:
    """Verkleinerte Fassung für die Bildprüfung (spart Tokens)."""
    from PIL import Image

    p = path_of(file)
    if not p.exists():
        return None
    im = Image.open(p)
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=80)
    return buf.getvalue()


# ---------------------------------------------------------------- Auswahl (Bildmodell)
class Choice(BaseModel):
    choice: int = Field(description="Nummer des passenden Bildes (1 …), 0 = keines passt")
    reason: str = Field(description="Kurz, warum (ein Satz)")


CHOOSE_SYSTEM = """Du wählst für ein sachliches, neutrales Nachrichten-Erklärvideo ein Foto aus. Du bekommst nummerierte Bilder und die
Beschriftung, unter der das Foto im Video erscheint, dazu den gesprochenen Satz und das Thema des Videos. Wähle das Bild, das genau
das Beschriebene zeigt und zum Thema passt – oder 0, wenn keines passt.
Ausschließen:
- Bilder, die etwas anderes zeigen als die Beschriftung (anderer Ort, andere Person, anderes Ereignis) oder bei denen das unklar ist,
- Bilder aus einem erkennbar anderen Land oder einer anderen Region als im Thema (Schilder, Flaggen, Sprache, Architektur),
- Situationen, die es im beschriebenen Vorgang so nicht gibt (z. B. Wahlkabine bei einer Abstimmung im Parlament),
- Werbung, Wahlplakate oder Parteilogos (außer die Beschriftung nennt genau das), Memes, Karikaturen, Texttafeln, Karten, Diagramme,
- unvorteilhafte, bloßstellende oder emotional aufgeladene Aufnahmen von Personen, Gewalt, Verletzte, Leichen, Kinder im Mittelpunkt,
- sehr unscharfe, verwackelte oder winzige Motive, Bilder mit Wasserzeichen.
Bevorzuge ruhige, gut erkennbare Aufnahmen, die neutral wirken."""


async def choose(s, cfg, label: str, intent: str, candidates: list[dict], ref_id: int | None = None,
                 context: str = "") -> tuple[int | None, float]:
    """Bildmodell wählt unter den gespeicherten Kandidaten (je ~500 px) → (Index oder None, Kosten in €)."""
    from app.llm.client import structured_call

    imgs = [(i, b) for i, c in enumerate(candidates) if (b := preview_jpeg(c["file"]))]
    if not imgs:
        return None, 0.0
    user = (f"Thema des Videos: {context}\n" if context else "") + \
        f"Beschriftung im Video: „{label}“\nGesprochen / Zweck: {intent}\nBilder: 1 bis {len(imgs)} (in dieser Reihenfolge)."
    res = await structured_call(s, cfg, system=CHOOSE_SYSTEM, user=user, schema=Choice, purpose="creator_images", ref_id=ref_id,
                                model=CHOOSE_MODEL, max_tokens=3000, effort="low", expected_output_tokens=150, budget_mode="ignore",
                                images=[b for _i, b in imgs])
    cost = float(res.cost_eur or 0)
    if res.status != "ok" or not res.parsed or not 1 <= res.parsed.choice <= len(imgs):
        return None, cost
    return imgs[res.parsed.choice - 1][0], cost


# ---------------------------------------------------------------- Auflösen
async def person_image(c: httpx.AsyncClient, name: str, hint: str = "") -> dict | None:
    """Standardbild einer Person (Wikidata P18) mit Lizenz, gespeichert; None, wenn es keins gibt oder die Lizenz nicht passt."""
    try:
        p = await wikidata_person(c, name, hint)
        if not p:
            return None
        files = await commons_files(c, [p["file"]])
        if not files:
            return None
        img = await store(c, {**files[0], "person": p["label"], "qid": p["qid"]})
        return img
    except httpx.HTTPError as e:
        log.warning("Personenbild %s: %s", name, e)
        return None


async def topic_candidates(c: httpx.AsyncClient, query: str, orientation: str = "landscape", n: int = 4) -> list[dict]:
    """Bis zu n gespeicherte Kandidaten (Commons zuerst, dann Pexels)."""
    found: list[dict] = []
    try:
        found += (await commons_search(c, query))[:n]
    except httpx.HTTPError as e:
        log.warning("Commons-Suche %s: %s", query, e)
    if len(found) < n:
        try:
            found += (await pexels_search(c, query, orientation))[: n - len(found)]
        except httpx.HTTPError as e:
            log.warning("Pexels-Suche %s: %s", query, e)
    stored = await asyncio.gather(*(store(c, x) for x in found[:n]))
    return [x for x in stored if x]


async def resolve(s, cfg, beats: list[dict], ref_id: int | None = None, orientation: str = "landscape",
                  context: str = "") -> tuple[list[dict], list[dict], float]:
    """Bilder zu den Storyboard-Bausteinen beschaffen (photo, portrait, people) → (Bausteine, verworfene, Kosten in €).
    Personen: Wikidata-Standardbild (ohne Bild bleibt der Baustein mit Initialen). Themenfotos: Kandidaten suchen und vom
    Bildmodell wählen lassen; passt keines, entfällt der Baustein."""
    cost = 0.0
    dropped: list[dict] = []
    sem = asyncio.Semaphore(4)
    async with _client() as c:
        people_cache: dict[str, dict | None] = {}
        used: set[str] = set()
        photo_lock = asyncio.Lock()

        async def person(name: str, hint: str) -> dict | None:
            key = _norm(name)
            if key not in people_cache:
                async with sem:
                    people_cache[key] = await person_image(c, name, hint)
            return people_cache[key]

        async def one(b: dict) -> dict | None:
            nonlocal cost
            blk = b.get("block")
            if blk == "portrait":
                img = await person(b.get("label", ""), b.get("text", ""))
                return {**b, "image": img} if img else b
            if blk == "people":
                items = []
                for it in b.get("items") or []:
                    img = it.get("image") or await person(it.get("label", ""), it.get("text", ""))
                    items.append({**it, "image": img} if img else it)
                return {**b, "items": items}
            if blk == "photo":
                async with photo_lock:  # nacheinander: schon verwendete Fotos werden nicht erneut gewählt
                    return await photo(b)
            return b

        async def photo(b: dict) -> dict | None:
            nonlocal cost
            cands = [x for x in await topic_candidates(c, b.get("query") or b.get("label", ""), orientation, n=6) if x["file"] not in used][:4]
            if not cands:
                dropped.append({"block": "photo", "part": b.get("part"), "at": b.get("at"), "reason": "kein frei nutzbares Foto gefunden"})
                return None
            idx, k = await choose(s, cfg, b.get("label", ""), b.get("intent") or b.get("query", ""), cands, ref_id, context)
            cost += k
            if idx is None:
                dropped.append({"block": "photo", "part": b.get("part"), "at": b.get("at"), "reason": "kein passendes Foto (Bildprüfung)"})
                return None
            used.add(cands[idx]["file"])
            return {**b, "image": cands[idx]}

        out = await asyncio.gather(*(one(b) for b in beats))
    return [b for b in out if b], dropped, cost


def used_images(beats: list[dict]) -> list[dict]:
    """Alle im Storyboard verwendeten Bilder (einmalig, Reihenfolge des Auftretens) – für den Bildnachweis."""
    seen, out = set(), []
    for b in beats or []:
        for img in [b.get("image")] + [it.get("image") for it in b.get("items") or []]:
            if img and img.get("file") not in seen:
                seen.add(img["file"])
                out.append(img)
    return out

"""Abo-Quellen: Login-Cookies je Quelle (per Handy übertragen) als Datei – nie in DB, Logs oder Git."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

DIR = Path(os.environ.get("PARALLAX_MEDIA_DIR", "/data/media")) / "secrets" / "sources"


def path(source_id: int) -> Path:
    return DIR / f"{source_id}.txt"


def save(source_id: int, netscape: str) -> int:
    """Netscape-cookies.txt speichern (chmod 600). Rückgabe: Anzahl Cookies."""
    rows = parse(netscape)
    if not rows:
        raise ValueError("Keine Cookies gefunden")
    DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(DIR.parent, 0o700)
    p = path(source_id)
    p.write_text(netscape)
    os.chmod(p, 0o600)
    return len(rows)


def delete(source_id: int) -> None:
    path(source_id).unlink(missing_ok=True)


def exists(source_id: int) -> bool:
    return path(source_id).exists()


def parse(txt: str) -> list[tuple[str, str, str]]:
    """→ [(domain, name, value)]"""
    out = []
    for line in txt.splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 7 and parts[5]:
            out.append((parts[0].lstrip(".").lower(), parts[5], parts[6]))
    return out


def header_for(source_id: int, url: str) -> dict:
    """Cookie-Header für die URL aus der gespeicherten Datei (Domain-Abgleich wie im Browser, vereinfacht)."""
    p = path(source_id)
    if not p.exists():
        return {}
    host = (urlsplit(url).hostname or "").lower()
    try:
        rows = parse(p.read_text())
    except OSError:
        return {}
    pairs = [f"{n}={v}" for d, n, v in rows if host == d or host.endswith("." + d)]
    return {"Cookie": "; ".join(pairs)} if pairs else {}

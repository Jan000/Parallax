"""Boilerplate aus Volltexten entfernen: Cookie-/Consent-Hinweise, Abo-Werbung, Feedback-Floskeln, Seiten-Konfiguration.

Zwei Stufen:
1. Feste Muster, die quellenübergreifend vorkommen (GLOBAL_LINES, Konfigurationszeilen wie „isPaid: false“).
2. Gelernt je Quelle: Zeilen, die eine Quelle in vielen verschiedenen Artikeln wiederholt (Tabelle source_boilerplate).
   Ziffern werden vor dem Vergleich vereinheitlicht („erstellt am 06.12.2026“ = „erstellt am 07.12.2026“).
   Gezählt wird jede Zeile höchstens einmal je Artikel; ab REPEAT_MIN Artikeln, deren Erscheinungsdaten mindestens
   DAYS_MIN Kalendertage umspannen, gilt sie als Boilerplate (so bleiben wiederholte Inhalte wie Artikel-Fassungen
   oder Liveticker erhalten).

Außerdem: Erkennung von Consent-/Zustimmungsseiten, auf die manche Websites statt des Artikels weiterleiten.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import text

LINE_MIN, LINE_MAX = 12, 260  # längere Zeilen sind Absätze mit Inhalt, kürzere zu unspezifisch
REPEAT_MIN = 5  # in so vielen Artikeln derselben Quelle …
DAYS_MIN = 3  # … verteilt über mindestens so viele Kalendertage → Boilerplate (mehrere Fassungen eines Artikels zählen nicht)

GLOBAL_LINES = re.compile(
    r"|".join([
        r"^dieser ausdruck wurde am .* erstellt",
        r"auf google als bevorzugte nachrichtenquelle hinzufügen",
        r"^lorem ipsum",
        r"you must enable advertisement tracking",
        r"browser extensions? seems? to be blocking",
        r"by continuing to browse our site you agree",
        r"(mit|ohne) werbung und tracking",
        r"der nutzung aller cookies zustimmen",
        r"^haben sie (eine meinung zu diesem artikel|fehler entdeckt)",
        r"^war (die zusammenfassung|dieser artikel) hilfreich",
        r"^danke für ihr feedback",
        r"^automatisch erstellt mit ki",
        r"^sie können den artikel leider nicht mehr aufrufen",
        r"^skript wurde nicht geladen",
        r"to read .{0,40} exclusive content .* subscribe",
    ]),
    re.I,
)
# Seiten-Konfiguration, die Extraktoren als Liste mitnehmen („- showPaywall: false“, auch über zwei Zeilen)
CONFIG_LINES = re.compile(r"(?m)^\s*-\s*[a-z]+[A-Z]\w*:\s*(?:\n\s*)?(?:true|false|null|\d+)\s*$")

CONSENT_URL = re.compile(r"/(consent|zustimmung|cookie-?consent|privacy-?center|datenschutz-?einstellungen)(/|\.|\?|$)|/tcf/", re.I)
CONSENT_TEXT = re.compile(
    # nur Zustimmungs-Sperrseiten; Hinweise zu eingebetteten Videos („enable advertisement tracking“) stehen auch
    # über echten Artikeln (France 24) und werden zeilenweise entfernt (GLOBAL_LINES)
    r"(der nutzung aller cookies zustimmen|mit werbung und tracking|pur-abo"
    r"|consent to (the )?(use|processing) of|we value your privacy)",
    re.I,
)


def norm_line(line: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d", "0", line.lower())).strip(" .·•-–")


def line_hash(normed: str) -> str:
    return hashlib.sha1(normed.encode()).hexdigest()[:16]


def candidate_lines(body: str) -> dict[str, str]:
    """Normalisierte Zeilen (Hash → Text), die als Boilerplate in Frage kommen; je Artikel eindeutig."""
    out = {}
    for raw in body.split("\n"):
        n = norm_line(raw)
        if LINE_MIN <= len(n) <= LINE_MAX:
            out[line_hash(n)] = n
    return out


def is_consent_page(final_url: str, body: str | None) -> bool:
    """Weiterleitung auf eine Zustimmungsseite statt des Artikels?"""
    if CONSENT_URL.search(final_url or ""):
        return True
    head = (body or "")[:600]
    return bool(CONSENT_TEXT.search(head))


def clean_body(body: str, learned: set[str] | frozenset[str] = frozenset()) -> str:
    """Boilerplate-Zeilen entfernen (feste Muster + gelernte Hashes der Quelle)."""
    body = CONFIG_LINES.sub("", body)
    keep = []
    for raw in body.split("\n"):
        n = norm_line(raw)
        if not n:
            keep.append("")
            continue
        if GLOBAL_LINES.search(n):
            continue
        if LINE_MIN <= len(n) <= LINE_MAX and line_hash(n) in learned:
            continue
        keep.append(raw.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()


async def learn(s, source_id: int, items: Iterable[tuple[str, datetime | None]]) -> None:
    """Zeilen neuer Rohtexte zählen (je Artikel einmal). items: (Rohtext, Erscheinungszeitpunkt)."""
    counts: dict[str, list] = {}
    now = datetime.now(UTC)
    for body, when in items:
        when = when or now
        for h, n in candidate_lines(body).items():
            c = counts.setdefault(h, [n, 0, when, when])
            c[1] += 1
            c[2], c[3] = min(c[2], when), max(c[3], when)
    if not counts:
        return
    v = list(counts.values())
    await s.execute(
        text(
            """INSERT INTO source_boilerplate (source_id, line_hash, line, n, first_seen, last_seen)
               SELECT :sid, x.h, x.l, x.n, x.f, x.t
               FROM unnest(CAST(:hs AS text[]), CAST(:ls AS text[]), CAST(:ns AS int[]), CAST(:fs AS timestamptz[]), CAST(:ts AS timestamptz[]))
                    AS x(h, l, n, f, t)
               ON CONFLICT (source_id, line_hash) DO UPDATE SET
                 n = source_boilerplate.n + EXCLUDED.n,
                 first_seen = least(source_boilerplate.first_seen, EXCLUDED.first_seen),
                 last_seen = greatest(source_boilerplate.last_seen, EXCLUDED.last_seen)"""
        ),
        {"sid": source_id, "hs": list(counts), "ls": [x[0] for x in v], "ns": [x[1] for x in v], "fs": [x[2] for x in v], "ts": [x[3] for x in v]},
    )


async def learned_hashes(s, source_ids: Iterable[int]) -> dict[int, set[str]]:
    ids = list(set(source_ids))
    out: dict[int, set[str]] = {i: set() for i in ids}
    if not ids:
        return out
    rows = await s.execute(
        text("""SELECT source_id, line_hash FROM source_boilerplate
                WHERE source_id = ANY(:ids) AND n >= :m AND last_seen::date - first_seen::date >= :d - 1"""),
        {"ids": ids, "m": REPEAT_MIN, "d": DAYS_MIN},
    )
    for sid, h in rows.all():
        out[sid].add(h)
    return out


async def prune(s) -> int:
    """Einmalige, lange nicht mehr gesehene Zeilen vergessen (hält die Tabelle klein)."""
    r = await s.execute(
        text("""DELETE FROM source_boilerplate
                WHERE (n < :m OR last_seen::date - first_seen::date < :d - 1) AND last_seen < now() - interval '14 days'"""),
        {"m": REPEAT_MIN, "d": DAYS_MIN},
    )
    return r.rowcount or 0

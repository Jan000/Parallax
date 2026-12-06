"""Zeitplan der automatischen Story-Analysen (alles in Europe/Berlin).

Läufe finden in festen Takten statt: ab `from_hour` alle `interval_min` Minuten, solange vor `to_hour`.
Der Worker prüft alle TICK_MIN Minuten, ob ein Takt fällig ist. Das Tageskontingent wird gleichmäßig auf die
verbleibenden Läufe verteilt, damit nicht alles in den ersten Stunden des Tages verbraucht wird.
"""

import math
from datetime import datetime, timedelta

TICK_MIN = 10
INTERVALS = (30, 60, 120, 180, 240, 360, 720)


def _slots(day: datetime, from_hour: int, to_hour: int, interval_min: int) -> list[datetime]:
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    out, m = [], from_hour * 60
    while m < to_hour * 60:
        out.append(start + timedelta(minutes=m))
        m += interval_min
    return out


def due_slot(now: datetime, from_hour: int, to_hour: int, interval_min: int, last_run: datetime | None) -> datetime | None:
    """Der Takt, der gerade (innerhalb eines Tick-Fensters) fällig ist und noch nicht gelaufen ist."""
    for s in _slots(now, from_hour, to_hour, interval_min):
        if s <= now < s + timedelta(minutes=TICK_MIN) and (last_run is None or last_run < s):
            return s
    return None


def runs_left(now: datetime, from_hour: int, to_hour: int, interval_min: int) -> int:
    """Anzahl der Läufe heute ab dem aktuellen Takt (inklusive)."""
    return sum(1 for s in _slots(now, from_hour, to_hour, interval_min) if s + timedelta(minutes=TICK_MIN) > now)


def next_run(now: datetime, from_hour: int, to_hour: int, interval_min: int, last_run: datetime | None) -> datetime | None:
    for d in range(0, 2):
        for s in _slots(now + timedelta(days=d), from_hour, to_hour, interval_min):
            if s + timedelta(minutes=TICK_MIN) > now and (last_run is None or last_run < s):
                return s
    return None


def per_run_limit(room: int, left: int, max_per_run: int) -> int:
    """Kontingent gleichmäßig verteilen: höchstens max_per_run, mindestens so viel, dass es bis Tagesende reicht."""
    if room <= 0 or left <= 0:
        return 0
    return min(max_per_run, math.ceil(room / left))


# ---------- Lageberichte je Thema ----------
REPORT_EVERY_H = (6, 12, 24, 48, 168)


def report_due(now: datetime, hour: int, every_h: int, last: datetime | None) -> bool:
    """Bericht fällig: zur vollen Ankerstunde (`hour`, bei < 24 h Takt auch +n·every_h) und seit dem letzten
    Bericht mindestens every_h Stunden (30 Min. Toleranz) vergangen."""
    step = min(every_h, 24)
    if (now.hour - hour) % step != 0 or now.minute >= TICK_MIN:
        return False
    return last is None or now - last >= timedelta(hours=every_h) - timedelta(minutes=30)


def next_report(now: datetime, hour: int, every_h: int, last: datetime | None) -> datetime | None:
    t = now.replace(minute=0, second=0, microsecond=0)
    if now.minute >= TICK_MIN:
        t += timedelta(hours=1)
    for _ in range(24 * 8 + 1):
        if report_due(t, hour, every_h, last):
            return t
        t += timedelta(hours=1)
    return None

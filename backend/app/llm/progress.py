"""Live-Fortschritt laufender LLM-Aufrufe und Rettung abgebrochener JSON-Ausgaben.

Der Stream liefert (1) Zusammenfassungen des Denkprozesses (thinking display "summarized") und (2) das
JSON der strukturierten Antwort Stück für Stück. Daraus werden Phase, aktueller Abschnitt und Anzahl der
bereits geschriebenen Einträge je Abschnitt abgeleitet und gedrosselt in llm_progress geschrieben –
in einer eigenen Session, damit App/API den Stand sehen, während der Aufruf noch läuft (auch aus dem Worker).
"""

import json
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text

from app.db.models import LlmProgress
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

FLUSH_SECONDS = 1.0
THINKING_KEEP = 60000  # Zeichen der Denk-Zusammenfassung, die gespeichert werden (neueste)


def scan_partial(text_: str) -> tuple[str | None, dict[str, int], str | None]:
    """Unvollständiges JSON-Objekt auswerten → (aktueller Top-Level-Schlüssel, Einträge je Listen-Schlüssel,
    erste fertige Überschrift). Robust gegen beliebige Abbruchstellen."""
    depth, in_str, esc = 0, False, False
    key, counts, buf, expect_key = None, {}, [], False
    headline = None
    for ch in text_:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
                s = "".join(buf)
                if depth == 1 and expect_key:
                    key, expect_key = s, False
                elif depth == 1 and key in ("neutral_headline", "title") and headline is None:
                    headline = s
                elif depth == 2 and key is not None:  # Listeneintrag als String (z. B. open_questions)
                    counts[key] = counts.get(key, 0) + 1
            else:
                buf.append(ch)
            continue
        if ch == '"':
            in_str, buf = True, []
        elif ch in "{[":
            if depth == 2 and ch == "{" and key is not None:
                counts[key] = counts.get(key, 0) + 1
            depth += 1
            if depth == 1:
                expect_key = True
        elif ch in "}]":
            depth -= 1
        elif ch == "," and depth == 1:
            expect_key = True
    return key, counts, headline


def _clean_cut(stack: list[str]) -> bool:
    """Schnitt nur auf Ebene des Hauptobjekts oder direkt in einer Liste – nie mitten in einem Listeneintrag."""
    return len(stack) <= 1 or stack[-1] == "]"


def salvage_json(text_: str) -> dict | None:
    """Abgebrochenes JSON-Objekt bis zum letzten vollständigen Wert kürzen und schließen."""
    stack: list[str] = []
    in_str = esc = False
    cut = None  # Position nach dem letzten vollständigen Wert innerhalb eines Containers
    for i, ch in enumerate(text_):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if stack:
                stack.pop()
            if _clean_cut(stack):
                cut = (i + 1, list(stack))
        elif ch == "," and _clean_cut(stack):
            cut = (i, list(stack))
    if cut is None:
        return None
    pos, open_ = cut
    candidate = text_[:pos].rstrip().rstrip(",") + "".join(reversed(open_))
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


async def expected_duration_ms(purpose: str, model: str, ref_id: int | None = None) -> int | None:
    """Median der Dauer bisheriger erfolgreicher Aufrufe (Themen-Analysen: nur gleicher Umfang)."""
    async with SessionLocal() as s:
        if purpose == "topic_analysis" and ref_id:
            med = (
                await s.execute(
                    text(
                        """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) FROM (
                             SELECT u.duration_ms FROM llm_usage u JOIN topic_analyses t ON t.id = u.ref_id
                             WHERE u.purpose = 'topic_analysis' AND coalesce(u.served_model, u.model) = :m AND u.status = 'ok'
                               AND u.duration_ms IS NOT NULL
                               AND t.depth = (SELECT depth FROM topic_analyses WHERE id = :rid)
                             ORDER BY u.ts DESC LIMIT 20) x"""
                    ),
                    {"m": model, "rid": ref_id},
                )
            ).scalar()
            return int(med) if med else None
        med = (
            await s.execute(
                text(
                    """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) FROM (
                         SELECT duration_ms FROM llm_usage WHERE purpose = :p AND coalesce(served_model, model) = :m
                           AND status = 'ok' AND duration_ms IS NOT NULL ORDER BY ts DESC LIMIT 20) x"""
                ),
                {"p": purpose, "m": model},
            )
        ).scalar()
        return int(med) if med else None


class Tracker:
    """Sammelt Stream-Ereignisse und schreibt den Stand gedrosselt in llm_progress."""

    def __init__(self, purpose: str, ref_id: int | None, model: str, expected_ms: int | None = None):
        self.purpose, self.ref_id, self.model, self.expected_ms = purpose, ref_id, model, expected_ms
        self.id: int | None = None
        self.thinking = ""
        self.text = ""
        self.phase = "start"
        self._last = 0.0

    async def start(self) -> None:
        try:
            self.expected_ms = self.expected_ms or await expected_duration_ms(self.purpose, self.model, self.ref_id)
            async with SessionLocal() as s:
                await s.execute(delete(LlmProgress).where(LlmProgress.started_at < datetime.now(UTC) - timedelta(days=2)))
                row = LlmProgress(purpose=self.purpose, ref_id=self.ref_id, model=self.model, expected_ms=self.expected_ms)
                s.add(row)
                await s.commit()
                self.id = row.id
        except Exception:  # Fortschritt ist nur Komfort – niemals den eigentlichen Aufruf gefährden
            log.exception("progress start")

    async def on_thinking(self, chunk: str) -> None:
        if chunk:
            self.thinking += chunk
            self.phase = "thinking"
            await self.flush()

    async def on_text(self, chunk: str) -> None:
        if chunk:
            self.text += chunk
            self.phase = "writing"
            await self.flush()

    async def flush(self, force: bool = False, status: str | None = None) -> None:
        if self.id is None or (not force and time.monotonic() - self._last < FLUSH_SECONDS):
            return
        self._last = time.monotonic()
        section, counts, headline = scan_partial(self.text)
        try:
            async with SessionLocal() as s:
                row = await s.get(LlmProgress, self.id)
                if row is None:
                    return
                row.phase = "done" if status else self.phase
                # als Liste speichern: JSONB sortiert Objekt-Schlüssel um, die Schreibreihenfolge soll erhalten bleiben
                row.section, row.counts, row.headline = section, [[k, v] for k, v in counts.items()], headline
                row.thinking = self.thinking[-THINKING_KEEP:]
                row.output_chars = len(self.text)
                row.updated_at = datetime.now(UTC)
                if status:
                    row.status, row.finished_at = status, datetime.now(UTC)
                await s.commit()
        except Exception:
            log.exception("progress flush")

    async def finish(self, status: str) -> None:
        await self.flush(force=True, status=status)


async def latest(purpose: str, ref_id: int) -> LlmProgress | None:
    async with SessionLocal() as s:
        return await s.scalar(
            select(LlmProgress)
            .where(LlmProgress.purpose == purpose, LlmProgress.ref_id == ref_id, LlmProgress.started_at >= func.now() - text("interval '1 day'"))
            .order_by(LlmProgress.started_at.desc())
            .limit(1)
        )


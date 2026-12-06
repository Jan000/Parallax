"""Übersetzung der gespeicherten Denk-Zusammenfassung ins Deutsche (auf Knopfdruck, mit Haiku).

Die API liefert die Zusammenfassung des Denkprozesses meist auf Englisch – unabhängig von der Prompt-Sprache.
Eine Anweisung „Denke auf Deutsch“ ändert daran nichts, verlängert aber nachweislich Denken und Ausgabe
(Test 12/2026: 3× Kosten, 5× Dauer) – daher wird stattdessen nachträglich übersetzt.
"""

from pydantic import BaseModel, Field

from app.db.models import LlmSettings, StoryAnalysis, TopicAnalysis
from app.db.session import SessionLocal
from app.llm.client import CallResult, structured_call

MODEL = "claude-haiku-5-5"
SYSTEM = (
    "Übersetze den folgenden Text vollständig und sinngetreu ins Deutsche. Er ist die Zusammenfassung des Denkprozesses "
    "einer Nachrichtenanalyse. Behalte Absätze bei, kürze und ergänze nichts, übersetze Eigennamen, Medientitel und "
    "Zitate aus Artikeln nicht. Kurz-IDs wie A12 bleiben unverändert."
)


class TranslationOut(BaseModel):
    text: str = Field(description="Die vollständige deutsche Übersetzung")


async def translate_thinking(kind: str, analysis_id: int) -> tuple[str | None, CallResult | None]:
    model_cls = StoryAnalysis if kind == "story" else TopicAnalysis
    async with SessionLocal() as s:
        row = await s.get(model_cls, analysis_id)
        if row is None or not row.thinking:
            return None, None
        if row.thinking_de:
            return row.thinking_de, None
        cfg = await s.get(LlmSettings, 1)
        max_tokens = min(64000, max(4000, len(row.thinking) // 2 + 2000))
        res = await structured_call(
            s, cfg, system=SYSTEM, user=row.thinking, schema=TranslationOut, purpose="translation", ref_id=analysis_id,
            model=MODEL, max_tokens=max_tokens, effort="low", expected_output_tokens=len(row.thinking) // 3,
            budget_mode="ignore",  # ausdrücklicher Knopfdruck mit angezeigtem Preis (< 1 Cent); Guthaben wird weiter geprüft
        )
        if res.status == "ok" and res.parsed:
            row.thinking_de = res.parsed.text.strip()
        await s.commit()
        return row.thinking_de, res

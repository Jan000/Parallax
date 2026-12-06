"""Erklärstufen: dieselbe Analyse einfach, standard oder für Fortgeschrittene erklärt – mit Glossar,
„Was bisher geschah“, Medienkompetenz-Hinweis und Gliederungshilfe. Nutzt nur das Material der Analyse
(und die früheren Storys desselben Dachthemas). Haiku, auf Abruf, je Analyse und Stufe gespeichert.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.creator.generate import Material, _story, _topic
from app.db.models import Explanation, LlmSettings, Story, StoryAnalysis, TopicAnalysis

PURPOSE = "explain"
LEVELS = {
    "einfach": "für Menschen ohne Vorwissen (z. B. Schülerinnen und Schüler ab 14): sehr kurze Sätze, keine Fachwörter ohne Erklärung, Alltagsvergleiche erlaubt; 120–180 Wörter",
    "standard": "für interessierte Erwachsene: klar und knapp, wichtige Zusammenhänge; 180–260 Wörter",
    "experte": "für Studierende und Fachpublikum: präzise Begriffe, rechtliche/politische/ökonomische Zusammenhänge, Unsicherheiten und Streitpunkte; 260–400 Wörter",
}


class Term(BaseModel):
    term: str
    explanation: str = Field(description="1–2 Sätze, passend zur Stufe. Bei politischen Schlagworten nur beschreiben, wer den Begriff wofür verwendet "
                                         "(z. B. „Brandmauer: Bezeichnung für den Beschluss von CDU, SPD, Grünen und anderen, nicht mit der AfD zusammenzuarbeiten“) – "
                                         "Parteien dabei nicht als demokratisch/undemokratisch, gut/schlecht einordnen.")


class Event(BaseModel):
    date: str = Field(description="Datum oder Zeitraum, wie im Material")
    text: str


class ExplainOut(BaseModel):
    explanation: str = Field(description="Die Erklärung in Absätzen (Markdown ohne Überschriften)")
    why_it_matters: str = Field(description="Warum ist das wichtig? 1–3 Sätze")
    background: list[Event] = Field(description="Was bisher geschah – nur aus dem Material, chronologisch, höchstens 8")
    glossary: list[Term] = Field(description="3–8 Begriffe, die zum Verständnis nötig sind")
    media_literacy: str = Field(description="Warum berichten die Medien-Bubbles hier unterschiedlich? Neutral, ohne Wertung, 2–4 Sätze; leer, wenn kein Unterschied erkennbar")
    questions: list[str] = Field(description="3–5 kritische Fragen, mit denen man das Thema selbst weiter prüfen kann")
    outline: list[str] = Field(description="Gliederungsvorschlag für ein Referat/eine Hausarbeit, 4–7 Punkte")


SYSTEM = """Du erklärst Nachrichten neutral und verständlich. Stufe: {level}.
- Nur das gelieferte Material verwenden; nichts ergänzen, was dort nicht steht. Unsicheres als unsicher kennzeichnen, Behauptungen mit Urheber.
- Keine Wertung von Parteien, Personen oder Medien.
- Politische Schlagworte und umstrittene Begriffe (z. B. „Brandmauer“, „Remigration“, „Heizungsgesetz“) beschreibend erklären: wer den Begriff verwendet und was damit gemeint ist – ohne die Sicht einer Seite zu übernehmen (nicht „demokratische Parteien“ als Gegensatz zu einer Partei).
- Amtliche Einstufungen (z. B. durch den Verfassungsschutz) mit Urheber nennen.
- Sprich den Leser direkt an, ohne Verweise wie „laut Material“; bei unsicheren Angaben „laut Berichten“.
- Datums- und Jahresangaben nur übernehmen, wenn sie im Material stehen – nichts ergänzen oder schätzen.
- Schreibe auf Deutsch."""


async def _material(s, kind: str, ref_id: int) -> tuple[Material, int]:
    m = Material()
    if kind == "story":
        an = await s.scalar(select(StoryAnalysis).where(StoryAnalysis.story_id == ref_id).order_by(StoryAnalysis.version.desc()).limit(1))
        if an is None:
            raise ValueError("Für diese Story gibt es noch keine Analyse.")
        await _story(s, m, ref_id)
        st = await s.get(Story, ref_id)
        if st and st.group_id:
            older = (await s.execute(
                select(Story.title, Story.first_seen).where(Story.group_id == st.group_id, Story.id != ref_id, Story.first_seen < st.first_seen)
                .order_by(Story.first_seen.desc()).limit(15)
            )).all()
            if older:
                m.lines.append("## Frühere Meldungen im selben Dachthema (für „Was bisher geschah“)\n" +
                               "\n".join(f"- {d:%d.%m.%Y}: {t}" for t, d in reversed(older) if t and d))
        return m, an.id
    t = await s.get(TopicAnalysis, ref_id)
    if t is None or not t.result:
        raise ValueError("Themen-Analyse nicht gefunden oder nicht fertig.")
    await _topic(s, m, ref_id)
    return m, t.id


async def explain(s, kind: str, ref_id: int, level: Literal["einfach", "standard", "experte"], force: bool = False) -> dict:
    from app.llm.client import structured_call

    m, analysis_id = await _material(s, kind, ref_id)
    cached = await s.scalar(select(Explanation).where(Explanation.kind == kind, Explanation.ref_id == analysis_id, Explanation.level == level))
    if cached and not force:
        return {**cached.result, "cached": True, "model": cached.model, "cost_eur": float(cached.cost_eur or 0)}
    cfg = await s.get(LlmSettings, 1)
    user = "Material:\n" + "\n".join(m.lines)
    res = await structured_call(s, cfg, system=SYSTEM.format(level=LEVELS[level]), user=user, schema=ExplainOut, purpose=PURPOSE,
                                ref_id=ref_id, model=cfg.verify_model, max_tokens=10000, effort="low", expected_output_tokens=1500,
                                budget_mode="ignore")
    if res.status != "ok" or not res.parsed:
        raise RuntimeError(res.detail or res.status)
    out = {**res.parsed.model_dump(), "level": level, "title": m.title, "created": datetime.now(UTC).isoformat(timespec="seconds")}
    if cached:
        cached.result, cached.model, cached.cost_eur = out, res.model, Decimal(str(res.cost_eur or 0))
    else:
        s.add(Explanation(kind=kind, ref_id=analysis_id, level=level, result=out, model=res.model, cost_eur=Decimal(str(res.cost_eur or 0))))
    await s.commit()
    return {**out, "cached": False, "model": res.model, "cost_eur": float(res.cost_eur or 0)}

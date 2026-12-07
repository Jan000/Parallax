"""PDF-Export von Story- und Themen-Analysen – inhaltlich 1:1 wie in der App, mit anklickbaren Original-Links.

Gerendert mit reportlab (platypus). Schrift: DejaVu (volle deutsche Typografie inkl. „“ – €).
"""

import io
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, KeepTogether, ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

TZ = ZoneInfo("Europe/Berlin")
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
MODEL_NAMES = {
    "claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5", "claude-fable-5-2": "Claude Fable 5.2",
}
DEPTH_LABEL = {"kompakt": "Kompakt", "standard": "Standard", "gruendlich": "Gründlich", "maximal": "Maximal"}
INK, MUTED, LINK, ERR = colors.HexColor("#1d1d22"), colors.HexColor("#6b6b75"), colors.HexColor("#1f5fae"), colors.HexColor("#b3261e")

_fonts_ready = False


def _fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    pdfmetrics.registerFont(TTFont("Sans", f"{FONT_DIR}/DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("Sans-Bold", f"{FONT_DIR}/DejaVuSans-Bold.ttf"))
    pdfmetrics.registerFont(TTFont("Serif-Bold", f"{FONT_DIR}/DejaVuSerif-Bold.ttf"))
    pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans", boldItalic="Sans-Bold")
    _fonts_ready = True


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Sans", fontSize=10, leading=14, textColor=INK, alignment=TA_LEFT)
    return {
        "brand": ParagraphStyle("brand", parent=base, fontSize=8, textColor=MUTED),
        "title": ParagraphStyle("title", parent=base, fontName="Serif-Bold", fontSize=19, leading=24, spaceBefore=4, spaceAfter=6),
        "meta": ParagraphStyle("meta", parent=base, fontSize=8.5, leading=12, textColor=MUTED),
        "h2": ParagraphStyle("h2", parent=base, fontName="Sans-Bold", fontSize=9, leading=12, textColor=MUTED, spaceBefore=12, spaceAfter=4),
        "h3": ParagraphStyle("h3", parent=base, fontName="Sans-Bold", fontSize=10.5, leading=14, spaceBefore=6, spaceAfter=1),
        "body": base,
        "lead": ParagraphStyle("lead", parent=base, fontSize=11, leading=16),
        "small": ParagraphStyle("small", parent=base, fontSize=8.5, leading=11.5, textColor=MUTED),
        "think": ParagraphStyle("think", parent=base, fontSize=8.5, leading=11.5, textColor=MUTED, spaceAfter=4),
    }


def _e(s: object) -> str:
    return escape(str(s or ""))


def _link(text: str, url: str) -> str:
    return f'<a href="{escape(url, {chr(34): "&quot;"})}" color="#1f5fae">{_e(text)}</a>'


def _when(v) -> str:
    if not v:
        return ""
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    return v.astimezone(TZ).strftime("%d.%m.%Y %H:%M")


class _Doc:
    def __init__(self, title: str):
        _fonts()
        self.st = _styles()
        self.flow: list = []
        self.title = title
        self.sections = 0

    def p(self, text: str, style: str = "body") -> None:
        if text:
            self.flow.append(Paragraph(text, self.st[style]))

    def h2(self, text: str, new_page: bool = True) -> None:
        """Abschnittsüberschrift. Jeder Abschnitt außer dem ersten (bleibt beim Titel) beginnt auf einer neuen Seite."""
        if new_page and self.sections > 0:
            self.flow.append(PageBreak())
        self.sections += 1
        self.p(_e(text.upper()), "h2")

    def bullets(self, items: list[str]) -> None:
        items = [i for i in items if i]
        if not items:
            return
        self.flow.append(
            ListFlowable(
                [ListItem(Paragraph(i, self.st["body"]), leftIndent=12, value="•") for i in items],
                bulletType="bullet", start="•", leftIndent=12, bulletFontName="Sans", bulletFontSize=9,
            )
        )

    def coverage(self, rows: list[tuple[str, str, str, bool]]) -> None:
        """rows: (Farbe, Bubble-Name, Wert, ist Blindspot)."""
        data, styles = [], [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)]
        for i, (color, name, value, blind) in enumerate(rows):
            data.append(["", Paragraph(_e(name), self.st["body"]),
                         Paragraph(f'<font color="{"#b3261e" if blind else "#6b6b75"}">{_e(value)}</font>', self.st["body"])])
            styles.append(("BACKGROUND", (0, i), (0, i), colors.HexColor(color)))
        t = Table(data, colWidths=[3 * mm, 95 * mm, 70 * mm])
        t.setStyle(TableStyle(styles + [("LEFTPADDING", (1, 0), (-1, -1), 6)]))
        self.flow.append(t)

    def build(self) -> bytes:
        buf = io.BytesIO()
        stamp = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")

        def footer(canvas, doc):
            canvas.saveState()
            canvas.setFont("Sans", 7.5)
            canvas.setFillColor(MUTED)
            canvas.drawString(18 * mm, 10 * mm, f"Parallax · KI-gestützte Analyse, bitte Originalquellen prüfen · erstellt {stamp}")
            canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Seite {doc.page}")
            canvas.restoreState()

        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                                title=self.title, author="Parallax")
        doc.build(self.flow, onFirstPage=footer, onLaterPages=footer)
        return buf.getvalue()


def _sources(ids: list, arts: dict) -> str:
    links = [_link(arts[i]["source_name"], arts[i]["url"]) for i in ids or [] if i in arts]
    return ("Quellen: " + ", ".join(links)) if links else ""


def _item(text: str | None, by: str | None, ids: list, arts: dict, st: dict) -> str:
    out = _e(text)
    if by:
        out += f' <font color="#6b6b75">— {_e(by)}</font>'
    src = _sources(ids, arts)
    if src:
        out += f'<br/><font size="8" color="#6b6b75">{src}</font>'
    return out


def _articles_by_bubble(d: _Doc, articles: list[dict], bubbles: list[dict]) -> None:
    by_bubble: dict[int, list] = {}
    for a in articles:
        by_bubble.setdefault(a["bubble_id"], []).append(a)
    for b in bubbles:
        lst = by_bubble.get(b["id"])
        if not lst:
            continue
        d.flow.append(CondPageBreak(30 * mm))
        d.p(f'<font color="{b["color"]}">■</font> {_e(b["name"])}', "h3")
        d.bullets([f'{_e(a["source_name"])} · {_when(a.get("published_at"))}<br/>{_link(a["title"], a["url"])}' for a in lst])


def _thinking(d: _Doc, thinking: str | None, thinking_de: str | None) -> None:
    text = thinking_de or thinking
    if not text:
        return
    d.h2("Gedankengang des Modells (Zusammenfassung" + (", übersetzt)" if thinking_de else ")"))
    for para in [p.strip() for p in text.split("\n\n") if p.strip()]:
        d.p(_e(para).replace("\n", "<br/>"), "think")


def _day(v) -> str | None:
    if not v:
        return None
    if isinstance(v, str):
        v = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return v.astimezone(TZ).strftime("%d.%m.")


def _stamp(d: "_Doc", label: str, when, model: str | None, articles: int, sources: int, oldest, newest, new: int, new_sources: int, note: str | None = None, teasers: int = 0) -> None:
    """Analyse-Stand: wann, womit, auf welcher Grundlage, und ob es seitdem Neues gibt."""
    rng = " – ".join(x for x in dict.fromkeys([_day(oldest), _day(newest)]) if x)
    txt = f"<b>{_e(label)} vom {_when(when)}</b>" + (f" · {_e(MODEL_NAMES.get(model, model))}" if model else "")
    txt += f"<br/>Grundlage: {articles} Artikel aus {sources} Quellen" + (f" ({rng})" if rng else "") + (f", {teasers} davon nur Teaser" if teasers else "")
    if note:
        txt += f"<br/>{_e(note)}"
    if new > 0:
        extra = f", davon aus {new_sources} bisher nicht berücksichtigten Quellen" if new_sources else ""
        txt += f'<br/><font color="#a8650f"><b>Seitdem {new} neue Artikel{extra} – in dieser Analyse nicht berücksichtigt.</b></font>'
    else:
        txt += "<br/>Bis zur Erstellung dieses PDFs keine neueren Artikel."
    d.p(txt, "small")


def story_pdf(s: dict, bubbles: list[dict]) -> bytes:
    """s: Story-Detail wie /stories/{id} (dict), bubbles: [{id, slug, name, color}]."""
    a = s.get("analysis")
    d = _Doc(a["neutral_headline"] if a else s["headline"])
    arts = {x["id"]: x for x in s["articles"]}
    d.p("PARALLAX · STORY", "brand")
    tags = (["Top-Story"] if s.get("is_top") else []) + (
        [{"left": "Blindspot: fehlt links", "right": "Blindspot: fehlt rechts"}.get(s.get("blindspot_side"), "Blindspot")] if s.get("blindspot_score") else []
    )
    d.p(_e(a["neutral_headline"] if a else s["headline"]), "title")
    d.p(_e(" · ".join(tags + [f'{s["source_count"]} Quellen', f'{s["article_count"]} Artikel', f'zuletzt {_when(s["last_updated"])}'])), "meta")
    if s.get("original_title") and a:
        d.p(f'Original: {_e(s["original_title"])}', "meta")
    b = s.get("analysis_basis")
    if a and b:
        _stamp(d, "KI-Analyse", a["created_at"], a["model"], b["articles"], b["sources"], b["oldest"], b["newest"], b["new_articles"], b["new_sources"],
               "Quellen mit ✓ flossen in die Analyse ein, NEU = danach eingegangen.", teasers=b.get("teasers") or 0)
        for x in s["articles"]:
            x["title"] = ("✓ " if x.get("in_analysis") else "NEU · " if x.get("after_analysis") else "") + x["title"]

    d.h2("Abdeckung nach Bubble")
    cov = {c["bubble_id"]: c for c in s["coverage"]}
    blind = set(s.get("blind_bubble_ids") or [])
    rows = []
    for b in bubbles:
        c = cov.get(b["id"])
        if c and c["source_count"] > 0:
            rows.append((b["color"], b["name"], f'{c["source_count"]} {"Quelle" if c["source_count"] == 1 else "Quellen"} · {round(c["coverage"] * 100)} %', False))
        else:
            rows.append((b["color"], b["name"], "Blindspot" if b["id"] in blind else "–", b["id"] in blind))
    d.coverage(rows)

    if a:
        if a.get("summary"):
            d.h2("Zusammenfassung", new_page=False)  # gehört mit Titel und Abdeckung auf Seite 1
            d.p(_e(a["summary"]), "lead")
        for title, key in (("Gesicherte Fakten", "facts"), ("Unbestätigte Behauptungen", "claims"), ("Meinungen & Wertungen", "opinions")):
            if a.get(key):
                d.h2(title)
                d.bullets([_item(x.get("text"), x.get("by"), x.get("article_ids", []), arts, d.st) for x in a[key]])
        if a.get("framing"):
            d.h2("Framing je Bubble")
            names = {b["slug"]: b for b in bubbles}
            for f in a["framing"]:
                b = names.get(f.get("bubble"), {"name": f.get("bubble"), "color": "#888888"})
                block = [Paragraph(f'<font color="{b["color"]}">■</font> {_e(b["name"])}', d.st["h3"])]
                if f.get("emphasis"):
                    block.append(Paragraph(f'<b>Schwerpunkt:</b> {_e(f["emphasis"])}', d.st["body"]))
                if f.get("tone"):
                    block.append(Paragraph(f'<b>Ton:</b> {_e(f["tone"])}', d.st["body"]))
                if f.get("wording"):
                    block.append(Paragraph("<b>Wortwahl:</b> " + ", ".join(f"„{_e(w)}“" for w in f["wording"]), d.st["body"]))
                src = _sources(f.get("article_ids", []), arts)
                if src:
                    block.append(Paragraph(src, d.st["small"]))
                d.flow.append(KeepTogether(block))
        if a.get("missing_context"):
            d.h2("Fehlender Kontext")
            d.p(_e(a["missing_context"]))
        d.p(f'<br/>KI-Analyse: {_e(MODEL_NAMES.get(a["model"], a["model"]))} · {_when(a["created_at"])}', "small")
    else:
        d.p("Für diese Story liegt keine KI-Analyse vor.", "small")

    d.h2("Originalquellen")
    _articles_by_bubble(d, s["articles"], bubbles)
    if a:
        _thinking(d, a.get("thinking"), a.get("thinking_de"))
    return d.build()


def topic_pdf(t: dict, bubbles: list[dict]) -> bytes:
    """t: Themen-Analyse wie /topics/{id} (dict)."""
    r = t.get("result") or {}
    d = _Doc(r.get("title") or t["query"])
    arts = {x["id"]: x for x in t["articles"]}
    names = {b["slug"]: b for b in bubbles}
    d.p("PARALLAX · THEMEN-ANALYSE", "brand")
    d.p(_e(r.get("title") or t["query"]), "title")
    d.p(_e(f'Thema „{t["query"]}“ · letzte {t["days"]} Tage · {DEPTH_LABEL.get(t["depth"], t["depth"])} · {len(t["articles"])} Artikel · '
           f'{MODEL_NAMES.get(t["model"], t["model"])} · {_when(t.get("finished_at") or t["created_at"])}'), "meta")
    f = t.get("freshness")
    if f:
        _stamp(d, "Themen-Analyse", f["analyzed_at"], None, f["articles"], f["sources"], f["oldest"], f["newest"], f["new_articles"], f["new_sources"],
               "Es gibt eine neuere Analyse zu diesem Thema." if f.get("newer_analysis_id") else None, teasers=f.get("teasers") or 0)
    if r.get("incomplete"):
        d.p(f'<font color="#b3261e">{_e(t.get("error") or "Unvollständig: Ausgabegrenze erreicht.")}</font>', "small")
    if r.get("overview"):
        d.h2("Überblick")
        d.p(_e(r["overview"]), "lead")
    if r.get("current_state"):
        d.h2("Aktueller Stand")
        d.p(_e(r["current_state"]))
    if r.get("timeline"):
        d.h2("Zeitachse")
        d.bullets([f'<b>{_e(e.get("date"))}</b> {_item(e.get("event"), None, e.get("article_ids", []), arts, d.st)}' for e in r["timeline"]])
    for title, key in (("Gesicherte Fakten", "facts"), ("Unbestätigte Behauptungen", "claims"), ("Meinungen & Wertungen", "opinions")):
        if r.get(key):
            d.h2(title)
            d.bullets([_item(x.get("text"), x.get("by"), x.get("article_ids", []), arts, d.st) for x in r[key]])
    if r.get("bubble_views"):
        d.h2("Sicht der Bubbles")
        for v in r["bubble_views"]:
            b = names.get(v.get("bubble"), {"name": v.get("bubble"), "color": "#888888"})
            block = [Paragraph(f'<font color="{b["color"]}">■</font> {_e(b["name"])}', d.st["h3"])]
            for label, key in (("Darstellung", "summary"), ("Betont", "emphasis"), ("Lässt weg", "omissions"), ("Ton", "tone")):
                if v.get(key):
                    block.append(Paragraph(f"<b>{label}:</b> {_e(v[key])}", d.st["body"]))
            src = _sources(v.get("article_ids", []), arts)
            if src:
                block.append(Paragraph(src, d.st["small"]))
            d.flow.append(KeepTogether(block))
    if r.get("blindspots"):
        d.h2("Blindspots")
        d.bullets([
            _item(b.get("text"), None, b.get("article_ids", []), arts, d.st)
            + (f'<br/><font size="8" color="#b3261e">fehlt in: {_e(", ".join(names.get(m, {"name": m})["name"] for m in b.get("missing_in", [])))}</font>'
               if b.get("missing_in") else "")
            for b in r["blindspots"]
        ])
    if r.get("open_questions"):
        d.h2("Offene Fragen")
        d.bullets([_e(q) for q in r["open_questions"]])
    if r.get("missing_context"):
        d.h2("Fehlender Kontext")
        d.p(_e(r["missing_context"]))
    d.h2("Ausgewertete Artikel")
    _articles_by_bubble(d, t["articles"], bubbles)
    _thinking(d, t.get("thinking"), t.get("thinking_de"))
    return d.build()


def dossier_pdf(data: dict, bubbles: list[dict]) -> bytes:
    """data: wie GET /dossiers/{id} (aktuelle oder gewählte Version)."""
    v = data["current"]
    d = _Doc(data["name"])
    arts = {x["id"]: x for x in data["articles"]}
    names = {b["slug"]: b for b in bubbles}
    d.p("PARALLAX · DOSSIER", "brand")
    d.p(_e(data["name"]), "title")
    d.p(_e(f'Stand Version {v["version"]} vom {_when(v["created_at"])} · {v["new_article_count"]} neue Artikel ausgewertet · '
           f'{MODEL_NAMES.get(v["model"], v["model"])} · {data["ticker_total"]} Artikel im Ticker'), "meta")
    latest = not data.get("versions") or data["versions"][0]["version"] == v["version"]
    if not latest:
        d.p(f'<font color="#a8650f"><b>Älterer Stand – neuester ist Stand {data["versions"][0]["version"]}.</b></font>', "small")
    elif data.get("new_since_current"):
        d.p(f'<font color="#a8650f"><b>Seit diesem Stand {data["new_since_current"]} neue Artikel im Ticker – noch nicht eingearbeitet.</b></font>', "small")
    if data.get("description"):
        d.p(_e(data["description"]), "small")
    d.h2("Aktueller Stand")
    d.p(_e(v["status_summary"]), "lead")
    if v.get("changes_since_last"):
        d.h2("Neu seit dem letzten Stand", new_page=False)
        d.bullets([_item(c.get("text"), None, c.get("article_ids", []), arts, d.st) for c in v["changes_since_last"]])
    if v.get("confirmed_facts"):
        d.h2("Gesicherte Fakten")
        d.bullets([("<b>NEU</b> " if f.get("new") and v["version"] > 1 else "") + _item(f.get("text"), None, f.get("article_ids", []), arts, d.st) for f in v["confirmed_facts"]])
    if v.get("contested_narratives"):
        d.h2("Umstrittene Narrative")
        for n in v["contested_narratives"]:
            block = [Paragraph(("<b>NEU</b> " if n.get("new") and v["version"] > 1 else "") + _e(n.get("claim")), d.st["h3"])]
            for p in n.get("positions", []):
                b = names.get(p.get("bubble"), {"name": p.get("bubble"), "color": "#888888"})
                block.append(Paragraph(f'<font color="{b["color"]}">■</font> <b>{_e(b["name"])}:</b> {_e(p.get("position"))}', d.st["body"]))
            src = _sources(n.get("article_ids", []), arts)
            if src:
                block.append(Paragraph(src, d.st["small"]))
            d.flow.append(KeepTogether(block))
    if v.get("timeline"):
        d.h2("Zeitachse")
        d.bullets([("<b>NEU</b> " if e.get("new") and v["version"] > 1 else "") + f'<b>{_e(e.get("date"))}</b> ' + _item(e.get("event"), None, e.get("article_ids", []), arts, d.st)
                   for e in reversed(v["timeline"])])
    if v.get("open_questions"):
        d.h2("Offene Fragen")
        d.bullets([_e(q) for q in v["open_questions"]])
    d.h2("Quellen dieses Stands")
    _articles_by_bubble(d, data["articles"], bubbles)
    _thinking(d, v.get("thinking"), None)
    return d.build()


def _md(text: str) -> list[tuple[str, str]]:
    """Einfaches Markdown → [(Stil, Absatz-HTML)]: Überschriften, Aufzählungen, **fett**, *kursiv*, Links."""
    import re

    out = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            continue
        style = "body"
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            style, line = "h3", m.group(2)
        bullet = re.match(r"^\s*(?:[-*•]|\d+\.)\s+(.*)", line)
        if bullet:
            line = "• " + bullet.group(1)
        h = _e(line)
        h = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" color="#3b5bdb">\1</a>', h)
        h = re.sub(r"\[([^\]]+)\]\(parallax://[^)]+\)", r"<b>\1</b>", h)
        h = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", h)
        h = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", h)
        out.append((style, h))
    return out


def chat_pdf(session: dict, items: list[dict]) -> bytes:
    """Gesprächsprotokoll des Recherche-Assistenten."""
    d = _Doc(session["title"])
    d.p("PARALLAX · RECHERCHE", "brand")
    d.p(_e(session["title"]), "title")
    d.p(_e(f'{_when(session["created_at"])} · Modell {session["model"]} · Kosten {session["cost_eur"]:.3f} €'.replace(".", ",", 1)), "meta")
    for it in items:
        if it["role"] == "user":
            d.p(f"<b>Frage</b> · {_when(it['created_at'])}", "h3")
            for st, h in _md(it["text"]):
                d.p(h, st)
            continue
        if it.get("tools"):
            d.p(_e("Recherche: " + " · ".join(t["label"] for t in it["tools"])), "meta")
        for a in it.get("actions", []):
            state = {"done": "ausgeführt", "declined": "abgelehnt", "failed": "fehlgeschlagen", "pending": "offen"}.get(a["status"], a["status"])
            d.p(_e(f"Vorgeschlagene Aktion: {a['summary']} – {state}"), "meta")
        if it.get("text"):
            for st, h in _md(it["text"]):
                d.p(h, st)
    return d.build()

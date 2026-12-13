"""Kern-Datenmodell (siehe docs/ARCHITECTURE.md)."""

from datetime import datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBED_DIM = 384


class Base(DeclarativeBase):
    pass


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Bubble(Base):
    __tablename__ = "bubbles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    color: Mapped[str] = mapped_column(String(9), default="#888888")
    description: Mapped[str | None] = mapped_column(Text)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    side: Mapped[str] = mapped_column(String(8), default="none", server_default="none")  # left | right | none


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(Text)
    feed_urls: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    country: Mapped[str | None] = mapped_column(String(8))
    language: Mapped[str | None] = mapped_column(String(8))
    # public | mainstream | alternative | primary | agency
    type: Mapped[str] = mapped_column(String(16), default="mainstream")
    bubble_id: Mapped[int] = mapped_column(ForeignKey("bubbles.id"))
    # Grenzfall: Medium steht zwischen zwei Bubbles. Zählt in der Abdeckung nur bei bubble_id, verhindert aber
    # einen Blindspot-Hinweis für die Seite der zweiten Bubble (siehe scoring/scorer.blindspot).
    secondary_bubble_id: Mapped[int | None] = mapped_column(ForeignKey("bubbles.id"), nullable=True)
    lean_lr: Mapped[float | None] = mapped_column(Float)  # -2 (links) .. +2 (rechts)
    establishment: Mapped[float | None] = mapped_column(Float)  # 0 alternativ .. 1 etabliert
    paywall: Mapped[str] = mapped_column(String(8), default="none")  # none | soft | hard
    subscription_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    credentials_ref: Mapped[str | None] = mapped_column(String(64))  # Name des Secrets in .env
    login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # Abo-Login per Handy übertragen
    login_status: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    fetch_interval_min: Mapped[int] = mapped_column(Integer, default=15)
    last_fetch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # {"status": "ok|error", "last_error": str, "consecutive_errors": int, "last_new": int, "etag": .., "modified": ..}
    health: Mapped[dict] = mapped_column(JSONB, default=dict)
    kind: Mapped[str] = mapped_column(String(12), default="rss", server_default="rss")  # rss | youtube | mediathek | podcast
    transcribe: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # Whisper für Beiträge ohne Untertitel
    media_config: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # z. B. channel_id, Mediathek-Suche
    suggested: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # Katalog-Vorschlag (noch nicht aktiviert)

    bubble: Mapped[Bubble] = relationship(lazy="joined", foreign_keys=[bubble_id])


class StoryGroup(Base):
    """Dachthema: langlebiger Schauplatz/Handlungsstrang (z. B. „Fußball-Bundesliga“, „Ukraine-Krieg“), bündelt Storys für die Startseite."""

    __tablename__ = "story_groups"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    label: Mapped[str] = mapped_column(String(96))
    category: Mapped[str] = mapped_column(String(32), default="Panorama", server_default="Panorama")
    status: Mapped[str] = mapped_column(String(12), default="active", server_default="active")  # active | archived
    story_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    relevance: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    last_updated: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()

    __table_args__ = (Index("ix_story_groups_status_updated", "status", "last_updated"),)


class Story(Base):
    __tablename__ = "stories"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    first_seen: Mapped[datetime] = _now()
    last_updated: Mapped[datetime] = _now()
    centroid: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    title: Mapped[str | None] = mapped_column(Text)  # Titel des repräsentativsten Artikels
    top_entities: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    article_count: Mapped[int] = mapped_column(Integer, default=0)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    bubble_count: Mapped[int] = mapped_column(Integer, default=0)
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    blindspot_score: Mapped[float] = mapped_column(Float, default=0.0)
    blindspot_side: Mapped[str | None] = mapped_column(String(8))  # Seite, die NICHT berichtet
    is_top: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | merged | archived
    merged_into: Mapped[int | None] = mapped_column(ForeignKey("stories.id"))
    group_id: Mapped[int | None] = mapped_column(ForeignKey("story_groups.id", ondelete="SET NULL"), index=True)  # Dachthema
    judged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # von der KI-Feinzuordnung geprüft
    image_article_id: Mapped[int | None] = mapped_column(BigInteger)  # Artikel, dessen Bild die Story-Karte zeigt
    category: Mapped[str | None] = mapped_column(String(32), index=True)  # Ressort; gesetzt = eingeordnet (auch als Einzelmeldung)
    analysis_needed: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index("ix_stories_last_updated", "last_updated"),
        Index("ix_stories_relevance", "relevance_score"),
    )


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    url_canonical: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    lead: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str | None] = mapped_column(Text)
    is_teaser_only: Mapped[bool] = mapped_column(Boolean, default=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = _now()
    language: Mapped[str | None] = mapped_column(String(8))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    entities: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    simhash: Mapped[int | None] = mapped_column(BigInteger)
    feed_rank: Mapped[int | None] = mapped_column(SmallInteger)
    # new -> extracted -> enriched -> clustered | duplicate
    state: Mapped[str] = mapped_column(String(16), default="new")
    duplicate_of: Mapped[int | None] = mapped_column(ForeignKey("articles.id"))
    story_id: Mapped[int | None] = mapped_column(ForeignKey("stories.id", ondelete="SET NULL"))
    tsv: Mapped[str | None] = mapped_column(TSVECTOR)
    body_tsv: Mapped[str | None] = mapped_column(TSVECTOR, deferred=True)  # Suchindex über Volltext/Transkript (Trigger)
    # Ergebnis des Volltextabrufs: ok | feed | jsonld | teaser | consent | paywall | http_<code> | error | skipped
    extract_status: Mapped[str | None] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(8), default="text", server_default="text")  # text | video | audio
    image_url: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)  # lokal zwischengespeichertes Vorschaubild
    media_url: Mapped[str | None] = mapped_column(Text)  # Video/Audio-Datei oder Abspielseite
    duration_s: Mapped[int | None] = mapped_column(Integer)
    transcript_source: Mapped[str | None] = mapped_column(String(12))  # subtitles | whisper | none
    transcript_state: Mapped[str | None] = mapped_column(String(12))  # pending | done | failed | skipped
    transcribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transcribe_s: Mapped[float | None] = mapped_column(Float)  # Bearbeitungszeit (Abruf bzw. Whisper)

    source: Mapped[Source] = relationship(lazy="joined")

    __table_args__ = (
        Index("ix_articles_state", "state"),
        Index("ix_articles_story", "story_id"),
        Index("ix_articles_published", "published_at"),
        Index("ix_articles_tsv", "tsv", postgresql_using="gin"),
    )


class StoryBubbleCoverage(Base):
    __tablename__ = "story_bubble_coverage"
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True)
    bubble_id: Mapped[int] = mapped_column(ForeignKey("bubbles.id", ondelete="CASCADE"), primary_key=True)
    article_count: Mapped[int] = mapped_column(Integer, default=0)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    coverage_score: Mapped[float] = mapped_column(Float, default=0.0)


class StoryAnalysis(Base):
    __tablename__ = "story_analyses"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[str] = mapped_column(String(128))
    neutral_headline: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    facts: Mapped[list] = mapped_column(JSONB, default=list)
    claims: Mapped[list] = mapped_column(JSONB, default=list)
    opinions: Mapped[list] = mapped_column(JSONB, default=list)
    framing: Mapped[list] = mapped_column(JSONB, default=list)
    missing_context: Mapped[str | None] = mapped_column(Text)
    input_article_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list)
    usage_id: Mapped[int | None] = mapped_column(BigInteger)  # Verweis auf llm_usage (Kosten)
    trigger: Mapped[str] = mapped_column(String(8), default="manual", server_default="manual")  # auto | topic | manual
    favorite_id: Mapped[int | None] = mapped_column(Integer)  # bei trigger=topic: auslösendes Thema
    thinking: Mapped[str | None] = mapped_column(Text)  # Zusammenfassung des Denkprozesses (von der API)
    thinking_de: Mapped[str | None] = mapped_column(Text)  # auf Wunsch übersetzt (die API liefert sie meist englisch)
    verification: Mapped[dict | None] = mapped_column(JSONB)  # Belegprüfung (app/verify/evidence.py)
    cited_studies: Mapped[dict | None] = mapped_column(JSONB)  # zitierte Studien/Berichte (app/research/cited.py)
    created_at: Mapped[datetime] = _now()


class Dossier(Base):
    __tablename__ = "dossiers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    entities: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    seed_text: Mapped[str | None] = mapped_column(Text)
    seed_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    match_threshold: Mapped[float] = mapped_column(Float, default=0.87)  # Cosinus-Schwelle für semantische Treffer
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # Ticker läuft
    update_interval_h: Mapped[int] = mapped_column(Integer, default=24)
    last_update_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()
    # Lebendes Dossier: automatische Delta-Updates per LLM
    auto_update: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    update_hour: Mapped[int] = mapped_column(SmallInteger, default=7, server_default="7")
    model: Mapped[str | None] = mapped_column(String(128))  # None = Standardmodell mit Budget-Guard
    effort: Mapped[str | None] = mapped_column(String(8))
    max_articles: Mapped[int] = mapped_column(SmallInteger, default=40, server_default="40")  # neue Artikel je Update
    days_initial: Mapped[int] = mapped_column(SmallInteger, default=14, server_default="14")  # Rückblick beim Anlegen
    last_update_status: Mapped[str | None] = mapped_column(String(16))  # ok | no_news | blocked | error | refused | truncated | running
    last_update_detail: Mapped[str | None] = mapped_column(Text)
    notify: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # Handy-Benachrichtigung bei neuem Stand


class DossierTicker(Base):
    __tablename__ = "dossier_ticker"
    dossier_id: Mapped[int] = mapped_column(ForeignKey("dossiers.id", ondelete="CASCADE"), primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True)
    matched_at: Mapped[datetime] = _now()
    match_score: Mapped[float] = mapped_column(Float, default=0.0)
    match_reason: Mapped[str | None] = mapped_column(String(32))

    __table_args__ = (Index("ix_ticker_dossier_time", "dossier_id", "matched_at"),)


class DossierVersion(Base):
    __tablename__ = "dossier_versions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dossier_id: Mapped[int] = mapped_column(ForeignKey("dossiers.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status_summary: Mapped[str] = mapped_column(Text)
    changes_since_last: Mapped[list] = mapped_column(JSONB, default=list)
    confirmed_facts: Mapped[list] = mapped_column(JSONB, default=list)
    contested_narratives: Mapped[list] = mapped_column(JSONB, default=list)
    timeline: Mapped[list] = mapped_column(JSONB, default=list)
    model: Mapped[str] = mapped_column(String(128))
    input_article_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list)
    created_at: Mapped[datetime] = _now()
    open_questions: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    trigger: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")  # auto | manual
    new_article_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    usage_id: Mapped[int | None] = mapped_column(BigInteger)
    thinking: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint("dossier_id", "version"),)


class LlmSettings(Base):
    """Singleton (id=1). API-Keys liegen NICHT hier, sondern in .env."""

    __tablename__ = "llm_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    primary_model: Mapped[str] = mapped_column(String(128), default="claude-opus-5-5")
    fallback_model: Mapped[str] = mapped_column(String(128), default="claude-sonnet-5-5")
    local_model: Mapped[str | None] = mapped_column(String(128))
    daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0.10"))
    monthly_budget_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("2.00"))
    warn_pct: Mapped[int] = mapped_column(SmallInteger, default=80)
    top_n_per_day: Mapped[int] = mapped_column(SmallInteger, default=20)
    effort: Mapped[str] = mapped_column(String(8), default="medium", server_default="medium")  # low | medium | high
    min_sources: Mapped[int] = mapped_column(SmallInteger, default=4, server_default="4")  # Mindestquellen für Analyse
    story_max_articles: Mapped[int] = mapped_column(SmallInteger, default=24, server_default="24")  # Höchstzahl Artikel je Story-Analyse
    # Belegprüfung der Analysen (eigenes Tagesbudget)
    verify_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    verify_model: Mapped[str] = mapped_column(String(128), default="claude-haiku-5-5", server_default="claude-haiku-5-5")
    verify_daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0.30"), server_default="0.30")
    # Creator-Modus: Profil für Faktenkarten und Standardwerte (app/creator/)
    creator_handle: Mapped[str] = mapped_column(String(60), default="", server_default="")
    creator_accent: Mapped[str] = mapped_column(String(7), default="#E0A23A", server_default="#E0A23A")
    creator_format: Mapped[str] = mapped_column(String(8), default="9x16", server_default="9x16")  # 9x16 | 4x5 | overlay
    creator_tone: Mapped[str] = mapped_column(String(10), default="sachlich", server_default="sachlich")
    creator_seconds: Mapped[int] = mapped_column(SmallInteger, default=60, server_default="60")
    creator_voice: Mapped[str] = mapped_column(String(20), default="thorsten", server_default="thorsten")  # Piper-Stimme (creator/voice.VOICES)
    creator_speech_rate: Mapped[float] = mapped_column(Float, default=1.0, server_default="1.0")  # Sprechtempo der Videostimme
    # Automatische Story-Analysen (Zeitplan in Europe/Berlin, siehe app/llm/schedule.py)
    auto_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    auto_from_hour: Mapped[int] = mapped_column(SmallInteger, default=6, server_default="6")
    auto_to_hour: Mapped[int] = mapped_column(SmallInteger, default=23, server_default="23")
    auto_interval_min: Mapped[int] = mapped_column(SmallInteger, default=60, server_default="60")
    auto_per_run: Mapped[int] = mapped_column(SmallInteger, default=3, server_default="3")
    auto_min_bubbles: Mapped[int] = mapped_column(SmallInteger, default=2, server_default="2")
    auto_reanalyze: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    auto_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Themen-Gruppierung der Startseite (LLM ordnet Storys übergeordneten Themen zu, Dubletten werden zusammengeführt)
    grouping_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    grouping_model: Mapped[str] = mapped_column(String(128), default="claude-haiku-5-5", server_default="claude-haiku-5-5")
    grouping_from_hour: Mapped[int] = mapped_column(SmallInteger, default=6, server_default="6")
    grouping_to_hour: Mapped[int] = mapped_column(SmallInteger, default=23, server_default="23")
    grouping_interval_min: Mapped[int] = mapped_column(Integer, default=120, server_default="120")
    grouping_max_stories: Mapped[int] = mapped_column(Integer, default=150, server_default="150")
    grouping_min_sources: Mapped[int] = mapped_column(SmallInteger, default=2, server_default="2")
    grouping_daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0.10"), server_default="0.10")
    grouping_merge: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    grouping_merge_threshold: Mapped[float] = mapped_column(Float, default=0.93, server_default="0.93")
    grouping_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grouping_last_status: Mapped[str | None] = mapped_column(Text)
    # KI-Feinzuordnung (cluster/judge.py): kleine neue Storys gegen nahe Kandidaten prüfen, eigenes Tagesbudget
    cluster_judge_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Einblicke: KI-Aufbereitung (Namen vereinheitlichen, Beziehungen benennen); täglicher Lauf für neue Namen
    insights_ai: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    insights_ai_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    insights_ai_last_status: Mapped[str | None] = mapped_column(Text)
    cluster_judge_model: Mapped[str] = mapped_column(String(128), default="claude-haiku-5-5", server_default="claude-haiku-5-5")
    cluster_judge_daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0.10"), server_default="0.10")
    cluster_judge_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cluster_judge_last_status: Mapped[str | None] = mapped_column(Text)
    # Medien
    media_thumbs: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    whisper_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    whisper_daily_minutes: Mapped[int] = mapped_column(Integer, default=180, server_default="180")
    youtube_transcripts: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    youtube_status: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # state, checked_at, error
    transcript_run: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # letzter Transkriptions-Lauf
    transcribe_every_min: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    youtube_per_run: Mapped[int] = mapped_column(Integer, default=6, server_default="6")
    youtube_gap_s: Mapped[int] = mapped_column(Integer, default=20, server_default="20")  # Pause zwischen YouTube-Abfragen
    # Recherche-Assistent
    chat_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    chat_model: Mapped[str] = mapped_column(String(64), default="claude-sonnet-5-5", server_default="claude-sonnet-5-5")
    chat_effort: Mapped[str] = mapped_column(String(8), default="medium", server_default="medium")
    chat_daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.50"), server_default="0.50")
    chat_max_rounds: Mapped[int] = mapped_column(Integer, default=8, server_default="8")
    chat_web_search: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    chat_web_search_max: Mapped[int] = mapped_column(Integer, default=5, server_default="5")  # Websuchen je Antwort
    chat_depth: Mapped[str] = mapped_column(String(12), default="gruendlich", server_default="gruendlich")  # schnell | gruendlich | tief
    # Audio-Briefings
    briefing_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    briefing_times: Mapped[list[str]] = mapped_column(ARRAY(String(5)), default=lambda: ["07:00", "18:00"], server_default="{07:00,18:00}")
    briefing_interval_h: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")  # 0 = feste Uhrzeiten
    briefing_from_hour: Mapped[int] = mapped_column(SmallInteger, default=7, server_default="7")
    briefing_to_hour: Mapped[int] = mapped_column(SmallInteger, default=22, server_default="22")
    briefing_minutes: Mapped[int] = mapped_column(SmallInteger, default=5, server_default="5")
    briefing_categories: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list, server_default="{}")
    briefing_dossiers: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    briefing_favorites: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    briefing_model: Mapped[str] = mapped_column(String(64), default="claude-sonnet-5-5", server_default="claude-sonnet-5-5")
    briefing_daily_budget_eur: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0.15"), server_default="0.15")
    briefing_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    briefing_last_status: Mapped[str | None] = mapped_column(Text)
    # Betrieb: Backups (Container „backup“ liest diese Werte) und Datenaufbewahrung
    backup_hour: Mapped[int] = mapped_column(SmallInteger, default=3, server_default="3")
    backup_keep_days: Mapped[int] = mapped_column(SmallInteger, default=14, server_default="14")
    retention_fulltext_days: Mapped[int] = mapped_column(Integer, default=180, server_default="180")  # 0 = nie kürzen
    retention_briefings_days: Mapped[int] = mapped_column(Integer, default=90, server_default="90")
    retention_jobs_days: Mapped[int] = mapped_column(Integer, default=14, server_default="14")
    retention_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_last_status: Mapped[str | None] = mapped_column(Text)
    # Anthropic-Guthaben (manuell, USD wie in der Console); Restguthaben = credit_usd − Kosten seit credit_set_at
    credit_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    credit_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credit_warn_usd: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("5"), server_default="5")
    credit_exhausted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    usd_eur_rate: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0.92"))
    # optionale Preis-Overrides: {"model": {"in": usd_per_mtok, "out": usd_per_mtok}}
    price_overrides: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = _now()


class LlmUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = _now()
    model: Mapped[str] = mapped_column(String(128))
    purpose: Mapped[str] = mapped_column(String(32))  # story_analysis | dossier_update | test
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    served_model: Mapped[str | None] = mapped_column(String(128))  # bei Refusal-Fallback abweichend
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0), server_default="0")
    status: Mapped[str] = mapped_column(String(16))  # ok | error | blocked | dry_run | refused | truncated
    detail: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_llm_usage_ts", "ts"),)


class TopicAnalysis(Base):
    """Manuell angestoßene Themen-Analyse über viele Artikel (Umfang wählbar)."""

    __tablename__ = "topic_analyses"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    query: Mapped[str] = mapped_column(Text)
    days: Mapped[int] = mapped_column(SmallInteger)
    depth: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))  # queued | running | done | error | blocked
    article_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    est_cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    result: Mapped[dict | None] = mapped_column(JSONB)
    verification: Mapped[dict | None] = mapped_column(JSONB)  # Belegprüfung (app/verify/evidence.py)
    error: Mapped[str | None] = mapped_column(Text)
    usage_id: Mapped[int | None] = mapped_column(BigInteger)
    favorite_id: Mapped[int | None] = mapped_column(Integer)  # gesetzt bei automatischem Lagebericht
    thinking: Mapped[str | None] = mapped_column(Text)  # Zusammenfassung des Denkprozesses (von der API)
    thinking_de: Mapped[str | None] = mapped_column(Text)  # auf Wunsch übersetzt (die API liefert sie meist englisch)
    created_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FavoriteTopic(Base):
    """Favorisiertes Thema (Suchbegriff) – speist Feed-Filter „Meine Themen“ und Analyse-Vorschläge."""

    __tablename__ = "favorite_topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    query: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    days: Mapped[int] = mapped_column(SmallInteger, default=7)
    created_at: Mapped[datetime] = _now()
    # Automatik je Thema: Story-Analysen zu passenden Storys (eigenes Modell/Effort/Kontingent)
    auto_stories: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    story_model: Mapped[str | None] = mapped_column(String(128))  # None = Standardmodell mit Budget-Guard
    story_effort: Mapped[str | None] = mapped_column(String(8))  # None = globaler Effort
    story_min_sources: Mapped[int] = mapped_column(SmallInteger, default=3, server_default="3")
    story_per_day: Mapped[int] = mapped_column(SmallInteger, default=5, server_default="5")
    # … und regelmäßiger Lagebericht (Themen-Analyse über `days` Tage)
    auto_report: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    report_every_h: Mapped[int] = mapped_column(SmallInteger, default=24, server_default="24")
    report_hour: Mapped[int] = mapped_column(SmallInteger, default=7, server_default="7")
    report_depth: Mapped[str] = mapped_column(String(16), default="standard", server_default="standard")
    report_model: Mapped[str | None] = mapped_column(String(128))
    report_last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SavedStory(Base):
    """Gemerkte Story (Lesezeichen)."""

    __tablename__ = "saved_stories"
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True)
    saved_at: Mapped[datetime] = _now()
    note: Mapped[str | None] = mapped_column(Text)


class LlmProgress(Base):
    """Live-Fortschritt eines laufenden LLM-Aufrufs (Phase, Abschnitt, Zusammenfassung des Denkprozesses)."""

    __tablename__ = "llm_progress"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32))
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    model: Mapped[str] = mapped_column(String(128))
    phase: Mapped[str] = mapped_column(String(16), default="start")  # start | thinking | writing | done
    section: Mapped[str | None] = mapped_column(String(32))
    counts: Mapped[dict] = mapped_column(JSONB, default=dict)
    headline: Mapped[str | None] = mapped_column(Text)
    thinking: Mapped[str] = mapped_column(Text, default="")
    output_chars: Mapped[int] = mapped_column(Integer, default=0)
    expected_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str | None] = mapped_column(String(16))
    started_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    title: Mapped[str] = mapped_column(Text, default="Neue Recherche", server_default="Neue Recherche")
    model: Mapped[str] = mapped_column(String(64))
    context: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")  # Einstieg: {"kind": "story", "id": 1}
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0), server_default="0")
    status: Mapped[str] = mapped_column(String(16), default="idle", server_default="idle")  # idle | running | waiting
    depth: Mapped[str] = mapped_column(String(12), default="", server_default="")  # zuletzt gewählte Recherchetiefe ("" = Standard)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[list] = mapped_column(JSONB)  # Anthropic-Content-Blöcke, unverändert (Thinking-Blöcke müssen zurückgegeben werden)
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0), server_default="0")
    created_at: Mapped[datetime] = _now()
    verification: Mapped[dict | None] = mapped_column(JSONB)  # Belegprüfung der Prüfantwort (app/verify/claims.py)


class ChatAction(Base):
    """Vom Assistenten vorgeschlagene Aktion mit Wirkung/Kosten – wird erst nach Bestätigung ausgeführt."""

    __tablename__ = "chat_actions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    tool_use_id: Mapped[str] = mapped_column(String(64))
    tool: Mapped[str] = mapped_column(String(48))
    input: Mapped[dict] = mapped_column(JSONB)
    summary: Mapped[str] = mapped_column(Text)
    quote: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12), default="pending", server_default="pending")
    result: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _now()


class Briefing(Base):
    """Audio-Briefing: neutrales Sprechskript über einen Zeitraum (wird in der App per Handy-TTS vorgelesen)."""

    __tablename__ = "briefings"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="running", server_default="running")  # running | done | empty | failed
    title: Mapped[str | None] = mapped_column(Text)
    sections: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
    story_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list, server_default="{}")
    model: Mapped[str | None] = mapped_column(String(64))
    minutes: Mapped[int] = mapped_column(SmallInteger, default=5, server_default="5")
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0), server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    heard_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Study(Base):
    """Studien-Archiv: jede je gefundene/gelesene Studie bleibt dauerhaft gespeichert (Volltext, Originaldatei)."""

    __tablename__ = "studies"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    openalex_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    doi: Mapped[str | None] = mapped_column(String(255), index=True)
    title: Mapped[str | None] = mapped_column(Text)
    year: Mapped[int | None] = mapped_column(SmallInteger)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    abstract: Mapped[str | None] = mapped_column(Text)
    fulltext: Mapped[str | None] = mapped_column(Text)
    fulltext_source: Mapped[str | None] = mapped_column(String(16))
    fulltext_url: Mapped[str | None] = mapped_column(Text)
    fulltext_status: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(Text)
    file_bytes: Mapped[int | None] = mapped_column(Integer)
    fulltext_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime] = _now()
    use_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class ActorProfile(Base):
    """Zwischenspeicher für Akteursprofile (app/research/actors.py), einige Stunden gültig."""

    __tablename__ = "actor_profiles"
    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB)
    built_at: Mapped[datetime] = _now()


class EntityName(Base):
    """Namensregister (Einblicke): spaCy-Typ je Schreibweise und KI-Normalform/-Art (app/insights/entities.py)."""

    __tablename__ = "entity_names"
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    ner_counts: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    ner_label: Mapped[str | None] = mapped_column(String(8))
    canonical: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str | None] = mapped_column(String(12))
    ai_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _now()


class Project(Base):
    """Recherche-Projekt: bündelt Material zu einem Thema (Storys, Analysen, Gespräche, Studien, Notizen …)."""

    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class ProjectItem(Base):
    __tablename__ = "project_items"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # story | topic | dossier | chat | study | article | actor | url | note
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    ref_text: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class CreatorOutput(Base):
    """Creator-Modus: Sprechskript, Faktenkarten und Quellenblock zu einer Story/Analyse/Prüfung/Projekt."""

    __tablename__ = "creator_outputs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    ref_id: Mapped[int] = mapped_column(BigInteger)
    params: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    result: Mapped[dict | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(64))
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    status: Mapped[str] = mapped_column(String(12), default="draft", server_default="draft", index=True)  # draft | published
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    freshness: Mapped[dict | None] = mapped_column(JSONB)  # Abgleich mit neueren Analysen (app/creator/update.py)
    video: Mapped[dict | None] = mapped_column(JSONB)  # animiertes Video: Status, Fortschritt, Fingerabdruck (app/creator/video.py)
    created_at: Mapped[datetime] = _now()


class Explanation(Base):
    """Erklärstufe zu einer Story-/Themen-Analyse (app/creator/explain.py), je Analyse und Stufe einmal erzeugt."""

    __tablename__ = "explanations"
    __table_args__ = (UniqueConstraint("kind", "ref_id", "level"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    ref_id: Mapped[int] = mapped_column(BigInteger)
    level: Mapped[str] = mapped_column(String(10))
    result: Mapped[dict] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(64))
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    created_at: Mapped[datetime] = _now()

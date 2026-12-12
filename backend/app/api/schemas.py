from datetime import datetime

from pydantic import BaseModel, ConfigDict


class BubbleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    slug: str
    name: str
    color: str
    description: str | None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    slug: str
    name: str
    url: str
    feed_urls: list[str]
    country: str | None
    language: str | None
    type: str
    bubble_id: int
    secondary_bubble_id: int | None = None
    lean_lr: float | None
    establishment: float | None
    paywall: str
    subscription_enabled: bool
    active: bool
    kind: str = "rss"
    transcribe: bool = False
    suggested: bool = False
    login_at: datetime | None = None
    login_status: str | None = None
    fetch_interval_min: int
    last_fetch_at: datetime | None
    health_status: str | None = None
    last_error: str | None = None
    article_count_24h: int = 0


class SourceUpdate(BaseModel):
    name: str | None = None
    feed_urls: list[str] | None = None
    bubble_id: int | None = None
    secondary_bubble_id: int | None = None  # 0 = Grenzfall-Zuordnung entfernen
    lean_lr: float | None = None
    establishment: float | None = None
    paywall: str | None = None
    subscription_enabled: bool | None = None
    credentials_ref: str | None = None
    active: bool | None = None
    fetch_interval_min: int | None = None
    type: str | None = None
    transcribe: bool | None = None


class SourceCreate(BaseModel):
    slug: str
    name: str
    url: str
    feed_urls: list[str]
    bubble_id: int
    type: str = "mainstream"
    country: str | None = None
    language: str | None = "de"
    lean_lr: float | None = None
    establishment: float | None = None
    paywall: str = "none"

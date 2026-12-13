"""Anreicherung: Embedding (multilingual-e5), Entitäten (spaCy), SimHash, Dubletten innerhalb einer Quelle."""

import asyncio
import hashlib
import logging
import re
from collections import Counter
from datetime import timedelta
from functools import lru_cache

from sqlalchemy import select, update

from app.core.config import get_settings
from app.db.models import Article
from app.db.session import SessionLocal

log = logging.getLogger(__name__)

_WORD = re.compile(r"\w+", re.U)
_ENT_LABELS = {"PER", "PERSON", "ORG", "LOC", "GPE", "NORP", "EVENT"}
_ENT_STOP = {"dpa", "afp", "reuters", "ap", "kna", "epd", "foto", "bild", "video", "getty images", "imago", "picture alliance"}


@lru_cache
def _embedder():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(get_settings().embedding_model, device="cpu")


@lru_cache
def _nlp(lang: str):
    import spacy

    name = "de_core_news_md" if lang == "de" else "en_core_web_md"
    return spacy.load(name, disable=["parser", "lemmatizer", "tagger", "morphologizer", "attribute_ruler", "senter"])


def embed_texts(texts: list[str]) -> list[list[float]]:
    # e5 erwartet ein Präfix; "query:" für symmetrische Ähnlichkeit
    vecs = _embedder().encode([f"query: {t}" for t in texts], batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    return [v.tolist() for v in vecs]


def normalize_entity(text: str) -> str | None:
    """Bereinigt eine Entität, Originalschreibweise bleibt erhalten (Vergleiche erfolgen kleingeschrieben)."""
    t = re.sub(r"\s+", " ", re.sub(r"[\"'„“”‚‘’«»]", "", text)).strip(" .,:;-–")
    if len(t) < 2 or t.lower() in _ENT_STOP or t.isdigit():
        return None
    return t


def extract_entities(texts: list[str], langs: list[str]) -> list[list[str]]:
    out: list[list[str]] = [[] for _ in texts]
    for lang in set(langs):
        idx = [i for i, lg in enumerate(langs) if lg == lang]
        nlp = _nlp(lang)
        for i, doc in zip(idx, nlp.pipe([texts[i] for i in idx], batch_size=32)):
            c: Counter[str] = Counter()
            surface: dict[str, str] = {}
            for ent in doc.ents:
                if ent.label_ in _ENT_LABELS and (n := normalize_entity(ent.text)):
                    c[n.lower()] += 1
                    surface.setdefault(n.lower(), n)
            out[i] = [surface[e] for e, _ in c.most_common(15)]
    return out


def simhash(text: str) -> int:
    tokens = _WORD.findall(text.lower())
    shingles = [" ".join(tokens[i : i + 3]) for i in range(max(1, len(tokens) - 2))]
    v = [0] * 64
    for sh in shingles:
        h = int.from_bytes(hashlib.blake2b(sh.encode(), digest_size=8).digest(), "big")
        for b in range(64):
            v[b] += 1 if h >> b & 1 else -1
    val = sum(1 << b for b in range(64) if v[b] > 0)
    return val - (1 << 64) if val >= 1 << 63 else val  # signed für BIGINT


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")


# Video-/Podcast-Beschreibungen: nach dem eigentlichen Text folgen je Kanal gleiche Blöcke (Hashtags, „Abonniere …“,
# Kanal-Links). Die dominierten das Embedding, sodass alle Videos eines Kanals eine Story bildeten (12/2026: Fox News 222,
# WELT/BILD/NIUS 475 Videos). Für das Embedding wird ab der ersten solchen Stelle abgeschnitten.
_MEDIA_CUT = re.compile(r"(https?://|www\.|#\w|🔔|👉|►|▶|➡|abonnier|subscribe|folg(?:e|t) uns|follow us|unsere? (?:youtube|kanäle|kanal)"
                        r"|mehr (?:videos|infos|dazu)|alle (?:videos|folgen)|watch more|more from|get the latest)", re.I)


def clean_media_lead(lead: str | None, limit: int = 600) -> str:
    t = (lead or "").strip()
    m = _MEDIA_CUT.search(t)
    if m and m.start() >= 40:
        t = t[: m.start()]
    elif m:  # Beschreibung beginnt mit Links/Werbung: nur Links und Hashtags entfernen
        t = re.sub(r"(https?://\S+|www\.\S+|#\w+)", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:limit]


def article_text(a: Article, body_chars: int = 600) -> str:
    lead = clean_media_lead(a.lead) if (a.media_type or "text") != "text" else (a.lead or "")
    parts = [a.title, lead]
    if a.body_text:
        parts.append(a.body_text[:body_chars])
    return ". ".join(p for p in parts if p)


async def enrich_pending(batch: int = 128) -> int:
    async with SessionLocal() as s:
        arts = (
            await s.scalars(select(Article).where(Article.state.in_(["extracted", "reenrich"])).order_by(Article.id).limit(batch).with_for_update(skip_locked=True, of=Article))
        ).unique().all()
        if not arts:
            return 0
        texts = [article_text(a) for a in arts]
        ner_texts = [article_text(a, 1500) for a in arts]
        langs = ["de" if (a.language or "de").startswith("de") else "en" for a in arts]

        vecs = await asyncio.to_thread(embed_texts, texts)
        ents = await asyncio.to_thread(extract_entities, ner_texts, langs)

        for a, v, e in zip(arts, vecs, ents):
            a.embedding, a.entities = v, e
            if a.state == "reenrich":
                # Transkript nachgeliefert: nur Embedding/Entitäten erneuern, Story-Zuordnung bleibt
                a.state = "clustered" if a.story_id else "enriched"
                continue
            a.simhash = simhash(f"{a.title} {a.lead or ''}")
            # Dublette innerhalb derselben Quelle (gleicher Artikel, andere URL)?
            since = (a.published_at or a.fetched_at) - timedelta(hours=48)
            prev = (
                await s.execute(
                    select(Article.id, Article.simhash).where(
                        Article.source_id == a.source_id, Article.id != a.id, Article.simhash.is_not(None), Article.fetched_at >= since
                    )
                )
            ).all()
            dup = next((pid for pid, ph in prev if hamming(ph, a.simhash) <= 3), None)
            if dup:
                a.state, a.duplicate_of = "duplicate", dup
            else:
                a.state = "enriched"
        await s.commit()
        return len(arts)


async def backfill_states() -> None:
    """Hilfsfunktion: Artikel erneut anreichern (z. B. nach Modellwechsel)."""
    async with SessionLocal() as s:
        await s.execute(update(Article).where(Article.state.in_(["enriched", "clustered"])).values(state="extracted", story_id=None))
        await s.commit()

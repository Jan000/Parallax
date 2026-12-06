# Parallax – Architektur- & Phasenplan

## Kontext
Selbstgehosteter, neutraler News-Aggregator (à la Ground News) für den Eigengebrauch. Backend auf diesem VPS (Ubuntu 26.04, 8 vCPU, 16 GB RAM, ~430 GB frei, Docker vorhanden, keine GPU), Android-App für das S24 Ultra (per Tailscale/adb angebunden). Kernidee: Alles ohne LLM (Ingestion, Clustering, Bubble-Scoring, Ticker) läuft lokal und gratis; das LLM wird nur gezielt für Top-Storys und Dossier-Updates genutzt → Ziel 0–2 €/Monat. Workspace `/home/claude-agent/workspace/Parallax` ist leer → Neuaufbau.

## Tech-Stack (Entscheidungen)
| Schicht | Wahl | Begründung |
|---|---|---|
| Backend | **Python 3.13 + FastAPI**, `uv` als Paketmanager | Bestes Ökosystem für Feeds/NLP/Embeddings |
| DB | **PostgreSQL 17 + pgvector** | Eine DB für Relationen, Volltext (`tsvector`, deutsch/englisch) und Vektorsuche |
| Jobs | **Procrastinate** (Postgres-basierte Task-Queue + Cron) | Kein Redis nötig, Jobs persistent und wiederholbar |
| Ingestion | `feedparser`, `httpx` (async), **trafilatura** (Volltext-Extraktion) | Robust, mehrsprachig |
| Embeddings | **`intfloat/multilingual-e5-small`** via ONNX/`sentence-transformers` auf CPU | DE/EN gemeinsam im selben Vektorraum → sprachübergreifendes Clustering, ~2–5 ms/Artikel |
| NER/Keywords | **spaCy** (`de_core_news_md`, `en_core_web_md`) | Entitäten fürs Cluster-Matching & Dossier-Zuordnung |
| LLM-Abstraktion | **LiteLLM** (als Library) | Provider-unabhängig (Anthropic, OpenAI, Gemini, Mistral, DeepSeek, OpenRouter, lokales Ollama), liefert Token-Usage + Preistabelle |
| Deployment | **Docker Compose** (`db`, `api`, `worker`), systemd-unabhängig | Reproduzierbar, einfache Backups (`pg_dump` per Cron) |
| Zugriff | API nur auf **Tailscale-Interface** gebunden + statisches Bearer-Token | Kein öffentlicher Port, kein TLS-Aufwand (Tailscale ist bereits fürs Handy im Einsatz) |
| Android | **Kotlin + Jetpack Compose (Material 3)**, Retrofit/OkHttp + kotlinx.serialization, **Room** (Offline-Cache), Hilt, WorkManager, OkHttp-SSE für Live-Ticker | Nativ, modern, gut auf dem S24U testbar via Skill `android-dev-test` |

## Architektur
```
 Quellen (RSS/Atom, Sitemaps, Behörden-Feeds, APIs)
        │  Ingestor (alle 5–15 min, ETag/If-Modified-Since)
        ▼
 articles ──► Extractor (trafilatura; Paywall→Teaser-Fallback, optional Abo-Cookies)
        ▼
 Enricher: Sprache, Embedding (e5), Entitäten (spaCy), Dedupe (URL-Kanon + SimHash)
        ▼
 Clusterer (inkrementell, online): Kandidaten-Storys der letzten 72h per pgvector-kNN
   + Entitäts-Jaccard + Zeitnähe → Score > Schwelle ⇒ zuordnen, sonst neue Story
   (nächtlicher Merge-/Split-Pass für Drift)
        ▼
 Scorer: Bubble-Abdeckung, Relevanz, Blindspot-Score, Top-Story-Rang  (alles SQL/Python, gratis)
        ├──► Dossier-Matcher → Live-Ticker (SSE, gratis)
        ▼
 LLM-Gateway (Budget-Guard) ──► Story-Analyse (nur Top-N/Tag) / Dossier-Updates (z. B. 2×/Tag)
        ▼
 FastAPI REST + SSE  ◄── Android-App (Tailscale)
```

### Bubble-Modell
- Jede Quelle hat eine konfigurierbare Zuordnung zu **einer Haupt-Bubble** (z. B. `oeffentlich_rechtlich`, `leitmedien_mitte_links`, `leitmedien_mitte_rechts`, `boulevard`, `alternativ_links`, `alternativ_rechts`, `international`, `primaerquelle`) plus optional Achsen-Werte (links/rechts −2…+2, Etabliert↔Alternativ) – frei editierbar, keine fest einprogrammierte Wertung.
- **Abdeckung pro Bubble** = Anteil der aktiven Quellen der Bubble, die über die Story berichten, gewichtet nach Zeit und Platzierung (Artikel-Anzahl, Feed-Position als Proxy für Prominenz).
- **Blindspot** = Story mit Gesamtrelevanz über Schwelle, bei der ≥1 Bubble Abdeckung ≈ 0 hat, während andere stark abdecken (normalisiert, damit große Bubbles nicht dominieren).
- **Relevanz/Top-Story** = Anzahl unabhängiger Quellen × Bubble-Breite × Aktualität (Decay).

### LLM-Gateway & Budget
- Konfig in DB (über App editierbar): `primary_model`, `fallback_model` (günstiger), optional `local_model` (Ollama), Tages-/Monatsbudget in €, Warnschwelle (z. B. 80 %), Top-N Storys/Tag, Dossier-Intervall.
- Vor jedem Call: Kosten-Schätzung (Token-Zählung × Preis) → Guard: < Warnschwelle normal; > Warnschwelle → Fallback-Modell; > Hard-Cap → kein Call, Story bleibt "unanalysiert" (Basisfunktionen laufen weiter).
- Jeder Call wird in `llm_usage` protokolliert (Modell, Tokens in/out, Kosten, Zweck, Story/Dossier-ID).
- Kostenminimierung: nur Top-N Storys mit ≥3 Quellen aus ≥2 Bubbles; Input = Titel + Lead + gekürzte Kernabsätze (Token-Limit pro Artikel), max. ~8 Artikel pro Story (repräsentativ pro Bubble gewählt); strukturierte JSON-Ausgabe; Re-Analyse nur bei signifikanter Änderung (neue Bubble / +50 % Artikel); Prompt-Caching für den statischen System-Prompt wo vom Provider unterstützt.
- Grobe Rechnung: ~20 Analysen/Tag × ~6k Input-Tokens + 2 Dossiers × 2/Tag → ~4–5 M Tokens/Monat → mit einem günstigen "Flash/Haiku-Klasse"-Modell im Bereich ~0,5–2 €/Monat (genaue Preise bei Implementierung aus aktuellen Provider-Docs prüfen).

### LLM-Ausgabe (Story-Analyse, JSON-Schema)
`neutral_headline`, `summary`, `facts[]` (Aussage + belegende Quell-IDs), `claims[]` (unbestätigt/umstritten + wer behauptet), `opinions[]`, `framing[]` (pro Bubble: Tonfall, Schwerpunkt, Wortwahl-Beispiele, Quell-IDs), `missing_context`. Links kommen immer aus der DB (Quell-IDs → URLs), nicht vom LLM → keine halluzinierten Links.

### Dossiers (2-Ebenen)
- **Definition:** Name, Keywords/Entitäten, optional Seed-Text → Seed-Embedding; Match = Keyword/Entität ODER Cosinus > Schwelle.
- **Live-Ticker:** Jeder neue Artikel wird beim Enrichen gegen aktive Dossiers geprüft → `dossier_ticker`-Eintrag + SSE-Push. Gratis.
- **Living Dossier:** Job im Intervall: Input = letzter Dossier-Stand (kompakt) + neue Story-Analysen/Ticker-Einträge seit letztem Update → LLM liefert *Delta*: `changes_since_last`, aktualisierte `confirmed_facts`, `contested_narratives` (pro Bubble), neue `timeline`-Events. Versioniert gespeichert (`dossier_versions`) → Verlauf einsehbar. Kein Update, wenn nichts Neues.

## Datenmodell (Kern)
- `bubbles(id, slug, name, color, description, sort)`
- `sources(id, name, url, feed_urls[], country, language, type{public,mainstream,alternative,primary,agency}, bubble_id, lean_lr, establishment, paywall{none,soft,hard}, subscription_enabled, credentials_ref, active, fetch_interval, last_fetch_at, health)`
- `articles(id, source_id, url_canonical UNIQUE, title, lead, body_text, is_teaser_only, published_at, fetched_at, language, embedding vector(384), entities jsonb, simhash, feed_rank, story_id, tsv)`
- `stories(id, first_seen, last_updated, centroid vector(384), top_entities, article_count, source_count, bubble_count, relevance_score, blindspot_score, is_top, status)`
- `story_bubble_coverage(story_id, bubble_id, article_count, source_count, coverage_score)`
- `story_analyses(id, story_id, version, model, neutral_headline, summary, facts jsonb, claims jsonb, opinions jsonb, framing jsonb, created_at, input_article_ids[])`
- `dossiers(id, name, description, keywords[], entities[], seed_embedding, active, update_interval, last_update_at)`
- `dossier_ticker(dossier_id, article_id, matched_at, match_score)`
- `dossier_versions(id, dossier_id, version, status_summary, changes_since_last, confirmed_facts jsonb, contested_narratives jsonb, timeline jsonb, model, created_at)`
- `llm_settings(singleton: primary_model, fallback_model, local_model, daily_budget_eur, monthly_budget_eur, warn_pct, top_n_per_day, api_keys_ref)`
- `llm_usage(id, ts, model, purpose, ref_id, tokens_in, tokens_out, cost_eur, status)`
- API-Keys/Abo-Credentials nur in `.env`/Docker-Secrets, nie in der DB im Klartext.

## API (Auszug)
`GET /stories?filter=top|blindspot|bubble:<slug>|all&cursor=` · `GET /stories/{id}` (Artikel, Coverage, Analyse) · `GET /dossiers`, `GET /dossiers/{id}` (aktuelle Version + Historie) · `GET /dossiers/{id}/ticker` + `GET /stream/ticker` (SSE) · `CRUD /sources`, `/bubbles`, `/dossiers` · `GET/PUT /settings/llm` · `GET /usage?range=day|month` · `POST /stories/{id}/analyze` (manuell, budget-geprüft) · `GET /health`

## Android-App (Screens)
1. **Feed** – chronologisch, Filter-Chips (Alle / Top / Blindspots / Bubble X), Story-Karte mit neutraler Überschrift (Fallback: Titel des repräsentativsten Artikels), kompakter **Bubble-Balken** (gestapelt, Farbe je Bubble, leere Segmente = Blindspot), Quellen-Anzahl.
2. **Story-Detail** – Fakten / Behauptungen / Meinungen, Framing-Vergleich pro Bubble (Tabs/Akkordeon), alle Originalartikel gruppiert nach Bubble (öffnen in Custom Tab).
3. **Dossiers** – Liste; Detail mit Tabs *Lage* (Status, Änderungen seit letztem Update, Fakten vs. Narrative), *Timeline*, *Live-Ticker* (SSE).
4. **Einstellungen** – Quellen (an/aus, Bubble-Zuordnung, Abo aktivieren), Bubbles, Modelle & Budget, **Verbrauch** (Tages-/Monatsbalken, Kosten pro Zweck, Restbudget, Warnstatus), Server-URL/Token.
- Ruhiges Design: kein Infinite-Engagement, keine Push-Flut (optional nur Dossier-Benachrichtigungen), Dark Mode, Offline-Cache via Room.

## Projektstruktur
```
Parallax/
  backend/  (pyproject.toml, app/{api,core,db,ingest,nlp,cluster,scoring,llm,dossier,jobs}, alembic/, tests/)
  config/   sources.yaml, bubbles.yaml (Startkatalog, per API änderbar)
  android/  (Gradle-Projekt, app/…, :core-network, :core-data, :feature-*)
  deploy/   docker-compose.yml, .env.example, backup.sh
  docs/     ARCHITECTURE.md
```

## Phasenplan
| Phase | Inhalt | Ergebnis / Abnahme |
|---|---|---|
| **0 – Fundament** | Repo, Docker Compose (Postgres+pgvector, api, worker), Alembic-Schema, Config, Tailscale-Binding, Token-Auth | `docker compose up` → `/health` von Handy erreichbar |
| **1 – Ingestion** | Startkatalog ~40–60 Quellen (ÖR, Leitmedien, alternative Medien links/rechts, international, Primärquellen: Bundesregierung, Destatis, RKI, EU, UN, Bundestag u. a.), Feed-Poller, Extraktion, Paywall-Fallback, Dedupe, Quellen-Health | Artikel laufen kontinuierlich ein, Health-Report pro Quelle |
| **2 – Clustering & Scoring** | Embeddings, NER, inkrementelles Clustering, Merge-Pass, Bubble-Coverage, Relevanz, Blindspots | Storys mit Bubble-Verteilung; manuelle Stichprobe der Cluster-Qualität, Schwellen kalibriert |
| **3 – API + Android MVP** | REST-Endpunkte; App: Feed, Filter, Bubble-Balken, Story-Detail (ohne LLM), Einstellungen/Quellen | App auf S24U installiert & per uiautomator/Screenshots getestet |
| **4 – LLM-Gateway & Analyse** | LiteLLM, Budget-Guard, Usage-Log, Story-Analyse (JSON-Schema), Settings/Verbrauch in App | Top-Storys mit neutraler Headline/Fakten/Framing; Budget-Cap per Test erzwungen |
| **5 – Dossiers & Live-Ticker** | Dossier-CRUD, Matcher, SSE-Ticker, inkrementelle Dossier-Updates, Versionierung, App-Screens | Live-Ticker aktualisiert sich in der App; Dossier-Delta nach Update sichtbar |
| **6 – Härtung & Komfort** | Abo-Quellen (Cookie/Login pro Quelle), Backups, Logging/Metrics, Retention (Volltext nach X Tagen kürzen), optionale Dossier-Benachrichtigungen, Quellen-Vorschläge | Stabiler Dauerbetrieb |

## Verifikation
- Backend: `pytest` (Clustering mit Fixture-Artikeln, Budget-Guard-Grenzfälle, Paywall-Fallback), Integrationstest mit echtem Feed-Lauf; `curl` gegen API über Tailscale-IP.
- LLM: Dry-Run-Modus (Kostenschätzung ohne Call) + ein echter Call mit Mini-Budget; prüfen, dass `llm_usage` die Kosten korrekt summiert und Hard-Cap greift.
- Android: Build & Install über Skills `android-remote-phone` + `android-dev-test`, UI-Flows per uiautomator, Screenshots von Feed/Detail/Dossier/Verbrauch, logcat ohne Fehler.

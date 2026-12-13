# CLAUDE.md – Arbeitsanleitung für Parallax

Parallax: selbst gehosteter, neutraler News-Aggregator mit Bubble-Analyse.
- Backend: FastAPI + Postgres/pgvector + Procrastinate in Docker Compose auf einem geteilten VPS.
- App: native Android-App (Kotlin/Compose).
- Überblick: `README.md`. Entwurfsentscheidungen: `docs/ARCHITECTURE.md`.

Sprache: Code-Kommentare, UI-Texte, Commit-Messages und Antworten an den Nutzer auf **Deutsch**.

## Regeln (verbindlich)

- **Nach jeder abgeschlossenen Änderung committen und pushen** (Branch `main`, Remote `git@github.com:Jan000/Parallax.git`). Das Repo nutzt **SHA-256**-Objekt-IDs.
- **Niemals committen:** `deploy/.env`, `android/local.properties`, Cookies, Tokens. API-Keys nie ausgeben, nur ihr Vorhandensein prüfen.
- **Docker immer mit `sudo docker …`**. Den Nutzer nicht zur Docker-Gruppe hinzufügen.
- **Der VPS ist geteilt** (Coolify, Keycloak, MySQL …): Ports vor Nutzung prüfen, keine fremden Container anfassen.
- **RAM ist knapp:** 16 GB, kein Swap, oft nur 2–7 GB frei. `/tmp` und das Scratchpad sind **tmpfs (RAM)**, daher **keine großen Downloads oder Modelle dorthin**, sondern auf Docker-Volumes (`models`, `media`) oder auf die Platte.
- **LLM-Tests:** Kostenpflichtige Tests bis **1 € gesamt** ohne Rückfrage, darüber vorher fragen. Kosten nennen.
- **Worker nicht neu starten, solange LLM-Jobs laufen:**
  ```bash
  sudo docker compose exec -T db psql -U parallax -d parallax -tAc \
    "select count(*) from procrastinate_jobs where status='doing' and queue_name='llm'"
  ```
- **Änderungen auf dem Handy testen.** Screenshots/UI-Dumps danach löschen (können persönliche Daten enthalten).
- **Niemals `adb kill-server`/`adb start-server`**, solange ein Gerät verbunden ist.
- **Neutralität:** keine Wertung von Quellen in Code oder Texten. Links in Analysen kommen immer aus der DB (IDs → URLs), nie vom LLM.

## Befehle

```bash
cd deploy
T=$(grep PARALLAX_API_TOKEN .env | cut -d= -f2)          # Token für curl (nicht ausgeben)
U=http://100.78.107.1:8100                                 # API (Tailscale-IP)

sudo docker compose build -q && sudo docker compose up -d   # Deploy (migrate läuft automatisch)
sudo docker compose up -d --no-deps api                     # nur API neu starten
sudo docker compose logs --since 10m worker | tail

# Tests (Quellcode gemountet, ohne neu zu bauen)
sudo docker compose run --rm --no-deps -T -v $PWD/../backend:/srv migrate pytest -q tests

# Python im laufenden Container
sudo docker compose exec -T worker python -c "…"
sudo docker compose exec -T db psql -U parallax -d parallax -c "…"
```

**Android:**
```bash
export ANDROID_SERIAL=100.81.8.74:5555          # S24 Ultra über Tailscale (Skill android-remote-phone bei Verbindungsproblemen)
cd android && ./gradlew -q assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell uiautomator dump /sdcard/u.xml && adb pull /sdcard/u.xml <scratchpad>/u.xml   # Koordinaten ermitteln
adb exec-out screencap -p > <scratchpad>/s.png
```

Bekannte Tipp-Koordinaten (1080×2340):
- Feed-Tabs y≈345, x = 152 / 408 / 680 / 952 (Überblick, Themen, Meldungen, Einblicke)
- Top-Bar-Icons y=187: Suche 460, Recherche 596, Dossiers 732, Bibliothek 866, Einstellungen 1000

## Architektur-Hinweise

- **Datenfluss:** `ingest/feeds.py` → `ingest/extract.py` → `nlp/enrich.py` → `cluster/clusterer.py` → `scoring/` → `dossier/matcher.py`. LLM: `llm/`, `cluster/grouping.py`, `dossier/update.py`.
- **Volltext-Abruf (`ingest/extract.py`):** Reihenfolge Feed-Volltext (`content:encoded`) → Webseite (trafilatura) → JSON-LD `articleBody` (nur wenn nicht `isAccessibleForFree: false`). Bot-Sperren (403) werden nicht umgangen – Ausnahme nur mit ausdrücklicher Freigabe des Nutzers je Quelle: `media_config.impersonate` (curl_cffi mit Chrome-Fingerabdruck für Feed und Seite, bisher nur SZ). Ergebnis in `articles.extract_status` (ok, feed, jsonld, teaser, consent, paywall, http_NNN, error); Volltextquote je Bubble/Quelle in `/system/status`. `media_config.via_curl` gilt auch für den Seitenabruf, `media_config.plain_ua` nutzt die Feedreader-Kennung ohne „Mozilla/5.0“ (FAZ), `media_config.link_rewrite = [alt, neu]` schreibt Feed-Links um.
- **Boilerplate (`ingest/boilerplate.py`):** feste Muster plus gelernte Zeilen je Quelle (`source_boilerplate`: ab 5 Artikeln über ≥ 3 Kalendertage, Ziffern vereinheitlicht). Zustimmungsseiten werden verworfen. Nachbereinigung des Bestands: `python -m app.ops.reclean [--dry-run]`.
- **Artikel-Status (`articles.state`):** `new` → `extracted` → `enriched` → `clustered`; daneben `duplicate`. Video/Audio-Beiträge starten bei `extracted` (kein Volltext). `reenrich` = Transkript nachgeliefert: Embedding/Entitäten werden neu berechnet, die Story bleibt.
- **Jobs (`jobs/tasks.py`):**
  - Queues: `default`, `llm` (Container `worker`) und `media` (Container `media`, mem_limit 2,5 GB, concurrency 1).
  - Periodische Tasks mit `queueing_lock`.
  - Der Worker liest `WORKER_QUEUES`/`WORKER_CONCURRENCY`.
- **LLM-Aufrufe** nur über `llm/client.structured_call(s, cfg, *, system, user, schema, purpose, ref_id, model, max_tokens, effort, expected_output_tokens, budget_mode)`:
  - Bucht automatisch in `llm_usage` und beachtet das Budget.
  - `budget_mode`: `auto | enforce | ignore`. `ignore` nur bei eigenem Budget, z. B. der Gruppierung.
  - Zwecke mit eigenem Tagesbudget (`budget.OWN_BUDGET`: chat, story_grouping, briefing, verification) zählen nicht gegen das allgemeine Tages-/Monatsbudget.
  - Adaptives Denken zählt gegen `max_tokens`, also großzügig bemessen.
- **Kostenangebote:** `llm/quote.py` (`quote_models`, `expected_output`).
- **Zeitpläne:** `llm/schedule.py` (`due_slot`, `next_run`).
- **Einstellungen** liegen in der Einzeilen-Tabelle `llm_settings` (id=1), auch für Gruppierung und Medien. Neue Einstellungen: Spalte per Migration + Pydantic-Modell + `GET/PUT /settings/<bereich>` nach dem Muster von `api/groups.py` bzw. `api/media.py`.
- **Migrationen:** `backend/alembic/versions/00NN_name.py`, fortlaufend nummeriert (`revision = "00NN"`). Server-Defaults setzen, damit bestehende Zeilen gültig bleiben.
- **Quellenkatalog:** `config/sources.yaml`.
  - `seed` legt nur fehlende Quellen an. Neue Quellen mit `suggest: true` starten inaktiv als Vorschlag.
  - Kandidaten vorher mit `scripts/check_candidates.py` prüfen.
  - Keine sanktionierten Staatsmedien (RT, Sputnik).
- **Medien:** Transkript-Warteschlange: `GET /media/transcripts` (App: Bilder, Videos & Transkripte → Warteschlange); YouTube und übrige Quellen werden je Lauf getrennt abgefragt, damit YouTube nichts verdrängt.
- **Medien-Dateien:**
  - Dateien liegen unter `/data/media` (Volume `media`): `thumbs/`, `work/` (temporär), `secrets/youtube_cookies.txt` (600, nie loggen).
  - YouTube: je Video **genau eine** Untertitelspur abrufen (`pick_track`), sonst gibt es 429.
  - Whisper verarbeitet in 10-Minuten-Stücken (`CHUNK_S`); ganze Dateien nie in den RAM laden.
- **Betrieb (`app/ops/`):**
  - Container `backup` (`deploy/backup.sh`) sichert täglich nach `deploy/backups/` (root, 600). Uhrzeit und Frist liest er aus `llm_settings`. `/backups/.request` löst ein Sofort-Backup aus.
  - `retention.py` läuft täglich: kürzt Volltexte, löscht alte Briefings und erledigte Jobs.
  - `status.py` liefert die Daten für `/system/status`.
- **Belegprüfung:** `app/verify/evidence.py` läuft als Job `run_verification` nach jeder Story-/Themen-Analyse (eigenes Tagesbudget `verify_daily_budget_eur`, Blöcke à 15 Aussagen). Neue Analysearten mit `article_ids` je Aussage dort einhängen (`statements`/`SECTIONS`). Mehrere Blöcke teilen die Quelltexte als gecachten Präfix (`structured_call(..., cache_prefix=)`), abgebrochene Blöcke werden halbiert erneut geprüft. Antworten im Modus „Behauptung prüfen“ prüft `app/verify/claims.py` (Job `run_claim_verification`) gegen das im Gespräch gelesene Material; Ergebnis in `chat_messages.verification`. Websuche-Treffer sind nur verschlüsselt im Verlauf: `claims.web_pages` lädt verlinkte, nicht per `read_url` gelesene Treffer für die Prüfung nach (auch im Creator-Check), lange Seiten per `focus` auf passende Absätze gekürzt. Qualitätsstatistik: `GET /verify/stats` (App: LLM-Einstellungen → „Qualität der Analysen“) – nach Prompt-/Modelländerungen dort prüfen, ob die Quote „belegt“ sinkt.
- **Clustering (`cluster/clusterer.py`):** Story = ein konkretes Ereignis samt Reaktionen; Themen über Tage verbindet das Dachthema. Zuordnung per Rückhalt (`choose_story`): ≥ `SUP_K` (2) Nachbarn der Story mit Ähnlichkeit ≥ `SUP_SIM` (0,92), bei Einzelartikel-Storys einer; ab `FOLLOWUP_H` (24 h) nach Story-Beginn + `AGE_PENALTY` (0,04) je Tag. Wortgleiche Agenturmeldungen anderer Quellen (`title_match` über `articles.title_key`, Trigramm-Index) zählen in den ersten 24 h als voller Rückhalt. Zusammenführen (`merge_pass`) nur absolut: Average-Linkage ≥ 0,93 und Anfänge ≤ 24 h auseinander (`merge_decision`, `dry_run=True` zeigt den Plan). Story-Mittelpunkte sind kein gutes Kriterium (große Storys werden zum Themenvektor). Kalibrierung 12/2026 gegen ~5000 Haiku-beurteilte Artikelpaare: Anteil echter Story-Nachbarn je Artikel 54 % → 80 %. Neu zuordnen: `python -m app.ops.recluster_all [--dry-run]` (übernimmt alte Story-IDs nach Überschneidung, aufgelöste werden `merged`, Sicherung der alten Zuordnung unter `/data/media/work/recluster_backup_*.json`). Option KI-Feinzuordnung (`cluster/judge.py`, Job `cluster_judge` alle 10 min, Queue `llm`, Standard aus, eigenes Tagesbudget `cluster_judge_daily_budget_eur`, über den Tag verteilt): Storys mit ≤ 3 Artikeln (< 24 h) mit Kandidaten ≥ 0,88 entscheidet Haiku (`effort=medium`, nur `sicher=true` wird zugeordnet; gemessen an Sonnet 79 % Präzision); `stories.judged_at`; API `GET/PUT /settings/cluster-judge`, `POST /cluster-judge/run`; App: Themen-Gruppierung → „Feinere Story-Zuordnung (KI)“. Dubletten der Gruppierung nur ≥ 0,93 und ≤ 24 h. Video-/Audio-Beschreibungen werden vor dem Einbetten ab Hashtags/Links/„Abonniere“ gekürzt (`enrich.clean_media_lead`). Clustern und Zusammenführen serialisiert `LOCK_ID`.
- **Quellen-Einordnung:** `sources.bubble_id` (zählt in Abdeckung) plus optional `secondary_bubble_id` („Grenzfall“, Katalog `bubble2`, Erstbelegung per Regel in Migration 0035). Grenzfälle verhindern nur einen Blindspot für die Seite der zweiten Bubble (`scorer.blindspot(partial=)`); App: Quellen-Dialog „Einordnung“, Story-Ansicht nennt Grenzfälle je Bubble.
- **Hängende Jobs:** `recover_stalled` (alle 10 min) schließt Jobs ohne lebenden Worker als `failed` ab.
- **Suche im Assistenten:** hybrid (`chat/tools.search_tsquery` Präfix mit Grundform + Embedding-Suche, RRF). `articles.tsv` = Titel/Vorspann (App- und Story-Suche), `articles.body_tsv` = Volltext/Transkript (bleibt nach der Retention erhalten). Werkzeuge liefern `text_kind` (fulltext/teaser/transcript), `get_story` zusätzlich `text_basis` je Bubble.
- **Recherchetiefe (`chat/agent.DEPTHS`):** `schnell | gruendlich | tief` je Frage (`AskIn.depth`, zuletzt gewählte in `chat_sessions.depth`, Standard `llm_settings.chat_depth`). Steuert Denktiefe, Websuchen/Arbeitsschritte (Faktor auf die Einstellungen) und die Zahl kritischer Durchsichten: Nach der fertigen Antwort sucht `_review` (strukturiert, Sitzungsmodell) mit Werkzeugen klärbare Lücken; gibt es welche, folgt eine versteckte Nutzer-Nachricht `[Nachrecherche]` und eine überarbeitete Antwort. `render()` blendet den Entwurf dann aus und zeigt die Punkte als Chips. Die Tiefenanweisung steht als eigener Textblock vor der Frage.
- **Websuche im Assistenten:** Anthropic-Server-Werkzeug `web_search` (`chat/agent.web_tools`, direkt ohne Code-Ausführung), an/aus und Höchstzahl je Antwort in `llm_settings.chat_web_search(_max)`; Kosten 0,01 $ je Suche werden in `llm_usage` mitgebucht. Mit Websuche ist der Antworttext an Quellenangaben in Blöcke geteilt: zum Anzeigen `api/chat.assistant_text` nutzen.
- **Primärquellen/Faktenchecks:** `app/research/primary.py` (Satellitenkatalog CelesTrak, Eurostat, abgeordnetenwatch, Faktenchecks, Wikipedia, Destatis mit `DESTATIS_USER`/`DESTATIS_PASSWORD`, DIP mit `DIP_API_KEY`). Keine internen Schlüssel fremder Websites verwenden. Faktencheck-Redaktionen nicht als neue Bubble-Quellen aufnehmen (Bubble-Zuordnung wäre eine Wertung), sondern per Suche bzw. als Feed bestehender Quellen.
- **Creator-Modus (`app/creator/`):** `generate.collect` baut das Material mit Prüfergebnissen (S-IDs, `sources[S].article_id`), `api/creator.py` erzeugt, kürzt bei Überlänge (Haiku) und stößt `run_creator_check` an (`creator/check.py`: Segmente/Karten erneut gegen Artikel bzw. Gesprächsmaterial prüfen, Ergebnis in `result.check`). `result.material` (Prompt-Material) bleibt intern gespeichert (Grundlage für `/creator/{id}/revise`), die API gibt es nicht aus. Abgeleitete Felder (Beschreibungen, Ablaufplan, Wortzahl) nach jeder Änderung mit `generate.refresh` neu berechnen. Karten: `generate.deck` + `cards.render_slide` (Formate in `cards.FORMATS`). Abschnitte ohne Quelle sind generiert Überleitungen (ungeprüft); selbst geschriebene/geänderte (`own`, gesetzt in `PUT /creator/{id}`) prüft der Check gegen das gesamte Material (`check.material_for`, Bezeichnungen „[S3] …“) und ordnet die gefundene Quelle zu. `revise` mit `action=belegen` formuliert einen Abschnitt anhand der Quelltexte neu (`G.GROUND_SYSTEM`) und stößt die Prüfung an. Veröffentlichte Videos gleicht der stündliche Job `creator_updates` (`creator/update.py`) mit neueren Analysen ab.
- **Animiertes Video (`creator/video.py`, `creator/voice.py`):** Job `render_creator_video(output_id, voice, fmt)` (Queue `media`) rendert mit Skia (Surface immer **BGRA**, RGBA ist ~5× langsamer) direkt in ffmpeg, 30 fps. Formate in `video.FORMATS` (`Geo`: Ränder/Schutzzonen, Skalierung `s`; 9x16, 4x5, 1x1, 16x9) – alle Maße im Code sind Gestaltungsgrößen, `Fonts` skaliert Schriften, `g.u()` Abstände. Text nie abschneiden: `fit` verkleinert bzw. lässt ganze Sätze weg, Listen enden mit „u. a.“ (`name_list`), Zahl+Einheit mit NBSP (`nb`), Untertitel je Satz ausgeglichen geteilt (`build_cues`, keine Ein-Wort-Blöcke). Stimme: Piper lokal (`/models/piper`, Phonem-Ausrichtung → Wortzeiten), Einstellungen `creator_voice`/`creator_speech_rate`. Karten ohne Segment werden über gemeinsame Quellen zugeordnet, außer `result.video_cards_manual` (im Videoskript festgelegt). Status je Format in `creator_outputs.video[fmt]` (`stale` über `content_hash`; bei Änderungen am Aussehen `RENDER_VERSION` erhöhen), Datei `/data/media/creator/<id>-<fmt>.mp4`. API: `GET/POST /creator/{id}/video`, `GET /creator/{id}/video.mp4?fmt=`, Skript-Editor: `GET /creator/{id}/video/scenes?fmt=` und `…/video/scene/{n}.png` (fertig aufgebaute Szene); Folientexte der Urteilsszene über `PUT /creator/{id}` (`verdict_claim`, `verdict_summary`). Vor Änderungen am Layout alle Szenen aller Formate als Kontaktbogen prüfen (`video.scene_png`). Behauptung/Begründung bereinigt `generate.deck` (`claim_text`, `complete_sentences`); der Prüfhinweis `caveat` erscheint nie auf Karten oder im Video.
- **KI-Storyboard (optional, `creator/storyboard.py`, `creator/blocks.py`, `creator/geo.py`):** `POST /creator/{id}/storyboard` lässt die KI Bausteine (`BLOCKS`: kinetic, number, compare, bars, line, donut, icons, parliament, steps, timeline, people, quote, highlight, headlines, map, versus, bubbles, coverage, card, verdict) an Wortgruppen des gesprochenen Texts verankern – **kein Code von der KI**. Zweistufig (`storyboard.make`): 1. Schnittplan (`PlanOut`: Baustein, Anker, Absicht), 2. Ausgestaltung je Familie (`FAMILIES` zahlen/texte/orte, eigene Schemas, parallel mit eigener Session, Material als gemeinsamer `cache_prefix`) – so bleiben die Schemas unter den API-Grenzen (24 optionale Felder, 16 Unionen; nur Pflichtfelder ohne Unionen). `validate` prüft deterministisch (Zahlen im Material/Skript/Karten, Sitzzahl im selben Satz wie die Partei, Zitate/Textstellen wörtlich, Personen im Material, Region in `geo.json.gz`, Quellen-IDs, Ankerwort im Text; Kernsätze ohne hängendes Funktionswort); Textaussagen (timeline, steps, versus, bubbles, people) prüft die Belegprüfung als Bereich `beats` (`run_creator_check(areas=["beats"])`), nicht belegte Bausteine lässt der Renderer weg. `PUT` = eigene Fassung (erneut geprüft), Textänderungen am Skript verankern das Storyboard neu. Video mit `story=true` rendert Einstellungen ab Ankerwort (`_story_scenes`: Bausteine verdrängen Grundeinstellungen, Titelszene ≥ `STORY_COVER_MIN`) mit Übergängen (`_story_frame`/`_transition_kind`: push, zoom, wipe, iris, slide, split, fade) und Kamerafahrt, ohne Storyboard bleibt es klassisch. Bausteine animieren sich selbst (Zählwerk `odometer`, Masken `rise`, Textmarker `marker`, Federn `spring`, Leuchten); Querformat teilt die Fläche (Grafik | Text). Abgeleitete Zahlen (Differenzen, Achsenwerte) nie ins Bild. Vor Änderungen Zwischenstände (mehrere Zeitpunkte je Baustein) in allen Formaten ansehen; Renderzeit ~30 ms/Bild. Kartendaten neu erzeugen: `scripts/build_geo.py` (Natural Earth, gemeinfrei), Kameraflug über `geo.scene`.
- **Lange Videos & Bilder (`creator/longform.py`, `creator/images.py`, `creator/parties.py`):** Länge frei 20 s–25 min (`CreatorIn.seconds`); ab `generate.LONG_FROM` (150 s) Exposé (`Outline`) → Kapitel (`ChapterOut`, erstes allein, Rest parallel mit gecachtem Material inkl. Quelltext-Auszügen); Segmente tragen `chapter`, Ergebnis `chapters`; Video zeigt Kapiteltafeln, Beschreibung YouTube-Kapitelmarken. Erzählregeln (`NEUTRAL_RULES`, `STORYCRAFT`) beruhen auf `docs/creator-erzaehlen.md`. Storyboard plant lange Videos abschnittsweise (`storyboard.chunks`). Fotos: Bausteine `photo` (Commons-Suche, optional Pexels mit `PEXELS_API_KEY`, Auswahl per Bildmodell `images.choose`) und `portrait`/`people` (immer Wikidata-Standardbild P18); nur gemeinfrei/CC0/CC BY/CC BY-SA/Pexels, Bildnachweis im Bild und in der Beschreibung; Wikimedia-Anfragen nacheinander (`images._get`, 429 → warten). Dateien `/data/media/creator/img/`. Parteien in Grafiken: reale Farben und Sitzordnung aus `parties.py`, nie von der KI.
- **Einblicke (`app/insights/attention.py`, `api/insights.py`, App `ui/Insights.kt`):** kostenlos per SQL, 10 min im API-Prozess zwischengespeichert. `GET /insights/topics` (Dachthemen × Bubbles; Bezug = einem Dachthema zugeordnete Artikel der Bubble), `GET /insights/names` (`persons=` Heuristik `is_person_like`), `GET /actors/insights` (Netzwerk der Ko-Nennungen + ‰ je Bubble; bis `limit`=100 Knoten, Kantenstärke = gemeinsam/√(A·B); Kante nur, wenn überzufällig (`edge_stats`: ≥ `MIN_SHARED` gemeinsame Artikel, z ≥ `MIN_Z` gegenüber A·B/N) – keine feste Zahl je Knoten, Layout serverseitig per numpy `_layout`: Kanten zur Mitte zählen nicht, Abstoßung ∝ Größe, Radien ausgeglichen, Überlappungen aufgelöst; Mediennamen aus `sources` ausgeschlossen). App `ui/NetworkGraph.kt`: Startansicht passt die 14 wichtigsten ein, sichtbare Knoten = 14 · (Zoom relativ)², Kanten ab einem Stärke-Quantil (Regler „alle ↔ nur starke“, Hineinzoomen senkt es), Beschriftungen ohne Überlappung (4 Positionen, Knoten als Hindernisse). Namensregister `entity_names` (Migration 0038): spaCy-Label je Schreibweise (`enrich.record_labels`, Bestand: `python -m app.ops.entity_types --days 30` im Worker) und KI-Normalform/-Art (`insights/entities.py`, Job `entity_normalize` täglich 04:40, Queue `llm`, Haiku, Schalter `llm_settings.insights_ai`, `GET/PUT /settings/insights`, `POST /insights/normalize`; Normalform nur übernommen, wenn im Bestand belegt – `accept_canonical`; Arten `noise`/`role` werden ausgeblendet). Netzwerk-Kanten auf **Satzebene** (`sentences`, Texte = Titel/Vorspann/4000 Zeichen Volltext), Gruppen per Louvain (`communities`, networkx, deterministisch). KI-Beschreibung (`insights/relations.py`, Job `actor_relations`, `GET/POST /actors/relations`, Cache in `actor_profiles` unter `rel|name|tage`, 24 h): Haiku benennt Beziehungen anhand von Beispielsätzen in Stufen (`LEVELS`: top 60 / more 150 / all; wichtigste Namen zuerst, `ordered_pairs`; nur fehlende Paare, Blöcke à `CHUNK`=60, Gruppen und Lesehilfe nur im ersten Block; Kostenangebot je Stufe inkl. Belegprüfung mit Prompt-Cache, `verify_estimate_eur`); Belege = Artikel-IDs der Beispielsätze aus der DB, danach `verify_result` (Belegprüfung). App: Farbe = Gruppe, Form = Art, Beziehungsname an den Linien des ausgewählten Knotens. Gesamtnetz aller Akteure (`insights/global_net.py`, Job `build_networks` alle 2 h, ~1 min, kein LLM; Cache in `actor_profiles` unter `net|7`/`net|30`; `GET /insights/network?days=` gzip, 202 solange es rechnet): alle Normalformen ≥ 3 Artikel (bis 25 000), Kanten je Artikel mit z ≥ 4 (Paare per numpy gezählt), Layout für die 1500 häufigsten, Rest neben die stärksten Nachbarn (`_place_tail`), Genitiv auch zum vollen Namen (`genitive_aliases`), je Name Bubble-Zähler `b` und Schwerpunkt `focus` (Index ≥ 1,6). App `ui/GlobalNetwork.kt` (Einblicke → „Netzwerk aller Akteure“, Vollbild-Route `network_all`): Suche mit Vorschlägen (Netz lokal, Server nur ohne Treffer), Filter Zeitraum/Art/Gruppe (Legende antippen)/Linien, Farbe nach Gruppe/Art/Bubble-Schwerpunkt; `NetworkGraph` zeichnet nur den Bildausschnitt, Maßstab aus der Breite. Index = geglätteter Bubble-Anteil / **ungewichteter** Mittelwert aller Bubbles (`PRIOR_N`), damit große Bubbles den Bezug nicht dominieren. Namen: Kurzformen/Genitiv → voller Name (`canonical_names`), Satzbruchstücke und Allerweltswörter raus (`is_clean_name`). Farben warm/kühl, nie Rot/Grün (keine Wertung). Offene Ideen E2–E11 in der README-Roadmap.
- **Behauptung prüfen:** Chat-Kontext `{"kind": "claim"}` → `CLAIM_PROMPT` in der ersten Nachricht (System-Prompt bleibt cachebar). App: `ui/Claim.kt`, Teilen-Intent in `MainActivity.handle`.
- **Studien (Chat-Werkzeuge `search_studies`/`get_study`):** `app/research/studies.py` über OpenAlex (optional `OPENALEX_API_KEY`), Volltexte: Archiv → Europe PMC → CORE (`CORE_API_KEY`; CORE-Dateiserver nie direkt abgreifen) → Open-Access-Fundstellen. Alles wird dauerhaft in `studies` archiviert (nie per Retention löschen). Volltexte nur aus Open-Access-Fundstellen, jede Weiterleitung wird auf öffentliche Adressen geprüft; Bot-Prüfseiten (Anubis, Cloudflare) erkennen und nicht umgehen.
- **Abo-Login je Quelle:** Cookies in `/data/media/secrets/sources/<id>.txt` (`ingest/cookies.py`). Die Extraktion nutzt sie, wenn `subscription_enabled` gesetzt ist. Inhalte nie loggen.
- **Vorlesen & Briefings:**
  - Sprechtext zentral in `app/speech/text.py`, Briefings in `app/briefing/generate.py` (eigenes Tagesbudget).
  - In der App: `audio/Tts.kt` (TextToSpeech, Satz-Warteschlange) und `audio/TtsService.kt` (MediaSession; die stille AudioTrack-Spur ist nötig, damit Medientasten ankommen).
  - `audio/BriefingWorker.kt` fragt `/notifications` ab.

## App-Konventionen

- **JSON:** `ApiJson` mit SnakeCase, `explicitNulls = false`, `encodeDefaults = false`.
  - Request-Modelle daher **ohne Defaults**; `""` bedeutet „Standard“.
  - Felder mit Ziffern brauchen `@SerialName` (z. B. `article_count_24h`).
- **Struktur:** `data/` (Api, Modelle je Bereich), `ui/` (Screens).
  - Zustand im `AppViewModel` als `StateFlow<Load<T>>`.
  - Navigation in `MainActivity.kt`.
- **Bilder:** `Thumb(path, w, h)` aus `ui/Media.kt` (Coil, Token-Header nur zum eigenen Server, `ServerAuth`). Respektiert `ImagePrefs.show`.
- **Analyse-Stand:** immer `AnalysisStamp` aus `ui/Freshness.kt` anzeigen (Alter, Modell, Datenbasis, neuere Artikel).
- **Teilen und PDF:** `ui/Share.kt` bzw. `backend/app/export/pdf.py`. Neue Analysearten dort ebenfalls mit Stand/Quellen ausgeben.
- **UI:** Material 3, kurze deutsche Texte. Tab-Titel einzeilig halten, Quellennamen in `FlowRow` (kein Umbruch mitten im Wort).

## Vorgehen bei neuen Features

1. Plan mit dem Nutzer abstimmen, wenn Kosten, Konten oder größere Architekturentscheidungen betroffen sind.
2. Backend: Migration → Modell → Logik → API → pytest (ohne echte LLM-Aufrufe).
3. Deploy und mit `curl` prüfen, bei Speicherintensivem mit `docker stats` beobachten.
4. App: Modelle → Api → ViewModel → UI, bauen, auf dem Handy testen, Screenshots löschen.
5. Committen und pushen (Commit-Message auf Deutsch, was und warum).

Offene Phasen: siehe Roadmap in `README.md`. Der Plan liegt bei Claude unter `~/.claude/plans/`.

# Parallax

**Selbst gehosteter, neutraler Nachrichten-Aggregator mit Bubble-Analyse.**
Parallax sammelt Meldungen aus über 100 Quellen aus dem gesamten Meinungsspektrum: öffentlich-rechtliche Sender, Leitmedien, Boulevard, alternative Medien von links bis rechts, internationale Medien und Primärquellen, außerdem YouTube-Kanäle, Mediathek-Sendungen und Podcasts. Es fasst gleiche Ereignisse zu **Storys** zusammen und zeigt, **welche „Bubble“ worüber berichtet, wie sie es tut und worüber sie schweigt** (Blindspots).

Alles ohne LLM läuft lokal und kostenlos: Abruf, Volltext, Embeddings, Clustering, Abdeckung, Ticker, Vorschaubilder und Transkripte. Ein LLM (Claude) kommt nur gezielt und budgetiert zum Einsatz, nämlich für Analysen, Dossier-Updates und die Themen-Gruppierung. Jeder Aufruf wird verbucht, vorher gibt es ein Kostenangebot.

Für den Eigengebrauch gebaut: Das Backend läuft auf einem VPS, die native Android-App greift über Tailscale darauf zu.

---

## Inhalt

1. [Funktionen](#funktionen)
2. [Architektur](#architektur)
3. [Repository-Struktur](#repository-struktur)
4. [Installation (Server)](#installation-server)
5. [Android-App](#android-app)
6. [Konfiguration](#konfiguration)
7. [Quellen & Bubbles](#quellen--bubbles)
8. [Medien: Bilder, Videos, Transkripte](#medien-bilder-videos-transkripte)
9. [LLM, Kosten & Budget](#llm-kosten--budget)
10. [Hintergrund-Jobs](#hintergrund-jobs)
11. [API-Referenz](#api-referenz)
12. [Betrieb & Wartung](#betrieb--wartung)
13. [Entwicklung & Tests](#entwicklung--tests)
14. [Datenschutz & Sicherheit](#datenschutz--sicherheit)
15. [Roadmap](#roadmap)

---

## Funktionen

### Nachrichten & Storys
- **Automatisches Clustering:** Artikel zum selben Ereignis werden zu einer Story zusammengefasst, auch über Sprachgrenzen hinweg (DE/EN in einem gemeinsamen Vektorraum).
- **Bubble-Abdeckung je Story:** Ein Farbbalken zeigt, welche der 8 Bubbles berichten. Ein **Blindspot** liegt vor, wenn eine Seite ein relevantes Thema ignoriert.
- **Startseite „Überblick“:** die wichtigsten Meldungen, danach Ressorts (Politik, Wirtschaft, Sport …) → **Dachthemen** (langlebige Handlungsstränge, vom LLM gebildet) → Storys; Einzelmeldungen kompakt.
- **Tab „Themen“:** knapper Index aller Dachthemen je Ressort (● = neu in 24 h).
- **Tab „Meldungen“:** chronologische Liste ab 3 Quellen, mit Volltextsuche.
- **Tab „Einblicke“:** Heatmap, wie viel Aufmerksamkeit jede Bubble welchen Dachthemen bzw. Personen gibt – im Vergleich zum Durchschnitt aller Bubbles, ohne Wertung. Auf der Akteursseite zusätzlich ein Netzwerk der Ko-Nennungen und die relative Sichtbarkeit je Bubble.
- **Dubletten-Zusammenführung** innerhalb von Dachthemen.
- **Vorschaubilder** für Storys und Artikel, **Video-/Audio-Kennzeichnung** (▶ Dauer, 🎧), Transkript per langem Druck.

### Analysen (LLM, optional)
- **Story-Analyse:** neutrale Überschrift, Zusammenfassung, belegte Fakten, umstrittene Behauptungen (wer behauptet was), Meinungen, **Framing je Bubble** (Tonfall, Schwerpunkt, Wortwahl) und fehlender Kontext. **Alle Links stammen aus der Datenbank**, nie vom LLM.
- **Themen-Analysen** über mehrere Storys hinweg (eigene Suchanfrage, wählbare Tiefe).
- **Analyse-Stand überall sichtbar:** Datum, Modell, Datenbasis (Artikel/Quellen/Zeitraum), Zahl der neueren Artikel seither, Hinweis auf eine neuere Analyse; in der Story ist markiert, welche Artikel verwendet wurden (✓) und welche danach eingingen (NEU).
- **Kostenangebot vor jedem Start** mit Modellwahl; Fortschrittsanzeige mit (übersetzbarem) Denkprozess.

### Dossiers
- **Live-Ticker** (SSE): Neue Artikel, die auf ein Dossier passen (Stichwörter, Entitäten, semantische Ähnlichkeit), erscheinen sofort. Kostenlos.
- **Lebende Dossiers:** Das LLM schreibt den Lagebericht regelmäßig oder manuell als Delta fort (bestätigte Fakten, umstrittene Narrative je Bubble, Zeitachse, offene Fragen). Alle Stände bleiben als Versionen erhalten.

### Bibliothek, Export & Teilen
- Gespeicherte Storys, Favoriten, Verlauf aller Analysen samt Kosten.
- **PDF-Export** von Story-, Themen- und Dossier-Analysen (jeder Abschnitt auf eigener Seite, mit Analyse-Stand).
- Teilen als formatierter Text (Messenger) inklusive Stand und Quellen.

### Quellen & Medien
- **112 Quellen im Katalog**, davon 61 geprüfte **Vorschläge** zum Aktivieren in der App.
- **Quelle per URL hinzufügen:** Webseite (RSS-Autodiscovery), Feed, YouTube-Kanal (auch `@Name` oder Video-Link) oder Podcast, mit Vorschau der letzten Einträge.
- **Transkripte:** Mediathek-Untertitel, YouTube-Untertitel (nach Google-Anmeldung über das Handy) und lokales **Whisper** für Podcasts/Videos ohne Untertitel.

### Recherche-Assistent (LLM, optional)
- **Chat mit Werkzeugen:** Claude durchsucht Storys, Artikel und Transkripte (Wortsuche mit Grundformen in Titel, Vorspann, Volltext und Transkript plus semantische Suche, zusammengeführt), liest Analysen, Dachthemen und Dossiers und antwortet mit Quellenlinks. Die Links kommen aus der Datenbank. Interne Verweise (`parallax://story/…`) öffnen direkt die App-Ansicht.
- **Studien:** Über OpenAlex (kostenlos, rund 250 Mio. Arbeiten) sucht der Assistent wissenschaftliche Studien und ordnet sie ein: Art (begutachtet, Preprint, Review), Studiendesign, Zitationen im Fachvergleich, Geldgeber und Rückzüge. Frei zugängliche Volltexte lädt er über Europe PMC, CORE (`CORE_API_KEY`, Personal: 1.000 Tokens/Tag) oder direkt als PDF/HTML (`app/research/studies.py`, curl_cffi mit Chrome-Fingerabdruck). Bot-Prüfseiten werden erkannt und nicht umgangen. Ohne API-Key gibt es ein gemeinsames Tageskontingent von etwa 100 Suchen; mit kostenlosem Key (`OPENALEX_API_KEY` in `deploy/.env`) etwa zehnmal so viel.
- **Studien-Archiv:** Jede je gefundene Studie bleibt dauerhaft gespeichert (Tabelle `studies`: Metadaten, vollständiger Abstract, Volltext; Originaldateien unter `/data/media/studies/`, soweit abrufbar). Erneutes Lesen kostet keine Abrufe; der Assistent durchsucht das Archiv mit `search_study_archive`. In der App: Bibliothek → Studien (Suche, Details, Volltext, archivierte Datei).
- **Live:** Die Antwort wird gestreamt (SSE), die laufenden Werkzeuge erscheinen als Chips.
- **Aktionen nur mit Bestätigung:** neue Story- oder Themen-Analyse, Dossier anlegen oder fortschreiben, Story merken. In der App erscheint eine Karte mit Kostenangebot und Modellwahl.
- **PDF:** Analysen und das Gesprächsprotokoll lassen sich als Anhang öffnen oder teilen.
- **Einstieg:** über das Sprechblasen-Symbol auf der Startseite oder mit „Fragen“ in Story, Themen-Analyse, Dossier und Dachthema (das Gespräch kennt dann den Bezug).
- **Kosten:** eigenes Tagesbudget (Standard 0,50 €). Prompt-Caching ist aktiv. Mit Sonnet kostet eine Frage etwa 3–8 Cent, mit Haiku unter 1 Cent.

### Behauptung prüfen
- Aussage eingeben, aus einer Story-Behauptung übernehmen („Wahrheitsgehalt prüfen →“) oder aus einer anderen App teilen („Teilen → Parallax“, z. B. aus TikTok oder dem Browser; ein enthaltener Link wird als Herkunft erkannt).
- Der Recherche-Assistent arbeitet im Prüfmodus (`CLAIM_PROMPT` in `app/chat/agent.py`): Teilaussagen, Belege nach Beweiskraft (Primärquellen > Studien > Faktenchecks > Berichterstattung), Kontext und Gegenpositionen, offene Fragen. Einordnung: stimmt, stimmt größtenteils, teils/teils, irreführend, falsch, nicht überprüfbar.
- Werkzeuge dafür (`app/research/primary.py`): Eurostat (Suche, Daten, Ranglisten), abgeordnetenwatch (Abstimmungen je Fraktion, Abgeordnetenprofile mit Nebentätigkeiten), Faktenchecks, Wikipedia, Webseiten/PDFs lesen (`read_url`), Destatis und Bundestag-DIP mit Zugangsdaten.
- Kosten mit Sonnet etwa 5–10 Cent je Prüfung.

### Verstehen: Erklärstufen
- In Story und Themen-Analyse: **Einfach erklärt** (ohne Vorwissen), **Standard**, **Für Fortgeschrittene** – jeweils mit „Warum wichtig“, „Was bisher geschah“ (aus den früheren Storys des Dachthemas), Begriffen, einer neutralen Erklärung, warum die Bubbles unterschiedlich berichten, Fragen zum Weiterdenken und einer Gliederung für Referat oder Hausarbeit.
- Nur aus dem Material der Analyse; Haiku auf Abruf (≈ 0,15 Cent), je Analyse und Stufe gespeichert (`app/creator/explain.py`, `POST /explain`).

### Creator-Modus (Video aufbereiten)
- Teilen-Menü in Story, Themen-Analyse und Recherche-Chat (auch Behauptungsprüfungen) sowie „Video“ im Projekt → **Für Video aufbereiten**.
- Ergebnis: Sprechskript für 30/60/90 Sekunden (Ton sachlich, locker oder jung; optional mit Quellen im Text), **Faktenkarten als Carousel** (Titelkarte, bei Behauptungsprüfungen eine Urteilskarte mit Einordnung, 3–6 Faktenkarten mit Status belegt/umstritten/unklar/Meinung, optional Kernzahl groß und Balkenvergleich, Abschlusskarte „Was noch offen ist“). Jede Karte trägt Quelle mit Datum, „Stand“ und das eigene Handle. Formate: **9:16** mit Schutzzonen für die Bedienelemente von TikTok/Reels/Shorts, **4:5** für den Instagram-Feed, **Overlay** (transparent) für den Videoschnitt. „Alle teilen“ teilt das ganze Carousel auf einmal, Alt-Texte zum Kopieren. **Creator-Profil** (Handle, Akzentfarbe, Standardformat/-ton/-länge): `/settings/creator`.
- Außerdem: Hinweise, was nicht als Tatsache dargestellt werden darf, und **Beschreibungen je Plattform** (YouTube mit Links ohne Tracking-Parameter; TikTok/Instagram ohne Links, dafür Quelle, Datum und Titel; Längengrenzen beachtet), ein **Kommentar zum Anpinnen** und Hashtags.
- **Vom Skript zum Video:** Skript und Karten in der App **bearbeiten** (Quellen-IDs bleiben, Karten werden neu gezeichnet), danach **„Meine Fassung prüfen“** (Belegprüfung + Neutralitätsprüfung mit Haiku, < 1 Cent). **Teleprompter** (Vollbild, Tempo im Sprechtakt einstellbar, Spiegeln, Kartenhinweise, Bildschirm bleibt an), **Probe hören** über die Sprachausgabe, **Ablaufplan** (Zeiten je Abschnitt und welche Karte eingeblendet wird) und **Untertitel als SRT** (`/creator/{id}/subtitles.srt`).
- Nur belegtes Material wird als Tatsache verwendet: Das Ergebnis der Belegprüfung fließt für Fakten, Zuschreibungen von Behauptungen/Meinungen, Zeitachsen und die Teilaussagen einer Behauptungsprüfung ein (nicht belegt → nicht verwenden, teilweise → vorsichtig mit Prüfhinweis). Behauptungen und Meinungen immer mit Urheber.
- **Zweite Belegprüfung des fertigen Skripts:** Jedes Segment und jede Karte wird erneut gegen ihre Quellen geprüft (Artikeltext bzw. das im Gespräch gelesene Material), Problemstellen werden in der App markiert. Läuft als Job nach dem Erzeugen, Kosten aus dem Budget der Belegprüfung (≈ 0,3 Cent).
- **Länge:** Ist das Skript mehr als 8 % zu lang, kürzt Haiku es ohne neue Aussagen. **Zeitlos:** keine relativen Zeitangaben, Karten ohne Video verständlich (Namen, Ort, Datum). Vor dem Erzeugen zeigt die App den Stand des Materials und seither eingegangene Artikel.
- **Neutralitätscheck:** Eigenes Skript einfügen → markierte Stellen (wertend, zugespitzt, unbelegt, Gegenposition fehlt) mit belegtem Formulierungsvorschlag.
- **Varianten und Nachbesserung:** je zwei alternative Titel und Einstiege zum Übernehmen per Tipp; jeden Abschnitt (oder das ganze Skript) per Tipp **kürzer**, **einfacher**, mit **Gegenposition** bzw. neuem Einstieg überarbeiten (Haiku, Bruchteil eines Cents, nur aus dem gespeicherten Material).
- **Meine Videos** (Bibliothek → Videos): alle Ergebnisse mit Status Entwurf/veröffentlicht, offenen Prüfhinweisen und Überholungs-Hinweis.
- **Hinweis bei Überholung:** Als veröffentlicht markierte Videos gleicht Parallax 30 Tage lang stündlich mit neueren Story-/Themen-Analysen ab (ohne neuere Analyse kein KI-Aufruf; je Stand einmal, Haiku ≈ 0,2 Cent). Überholte Aussagen meldet das Handy („Dein Video ist teilweise überholt“), mit vorbereitetem Update-Kommentar zum Anpinnen (`app/creator/update.py`).
- **Animiertes Video:** Auf Knopfdruck rendert der Server ein fertiges Video (MP4, 30 fps) in **9:16, 4:5, 1:1 oder 16:9** – Titelszene, Faktenkarten mit Status-Badge, hochzählenden Kernzahlen und wachsenden Balken, große Wort-für-Wort-Untertitel bei Abschnitten ohne Karte (mit Quellenzeile), Urteilsstempel bei Behauptungsprüfungen, Abschluss mit offenen Punkten und Quellen. Gesprochen von einer lokalen Neuronalstimme (Piper: Thorsten oder Kerstin, Sprechtempo im Creator-Profil) mit Untertiteln im Wortakt, oder ohne Stimme für die eigene Aufnahme. Alles lokal (Skia + ffmpeg, Queue `media`), ohne LLM-Kosten, etwa 1–2 Minuten für 60 Sekunden Video. In der App: Fortschritt, Wiedergabe mit Suchleiste und Vollbild (Media3), Teilen; Hinweis, wenn Skript, Karten oder Profil seitdem geändert wurden. **KI-Storyboard (optional, sonst klassisch):** Die KI plant in zwei Schritten (Schnittplan, dann Ausgestaltung je Bausteinfamilie mit eigenem Schema) alle 3–4 Sekunden einen Baustein – Kernsatz (Wörter aus Masken, Textmarker, Umriss-Echo), Zahl als Zählwerk mit Strahlenkranz, Vergleich als Säulen mit Abstandsfläche, Balken/Säulen mit Glanzlicht, Verlauf mit Leuchtstift und Sprechblase, Anteil als Ring mit Skalenkranz, „X von Y“-Figuren in Fallwelle, Sitzverteilung mit einfliegenden Sitzen und Mehrheitslinie, Ablauf mit wanderndem Lichtpunkt, Zeitachse mit Kamerafahrt, Personen mit Monogramm, Zitat und markierte Artikelstelle mit Textmarker, Schlagzeilen-Stapel (Überschriften aus der Datenbank), Karte mit Kameraflug über mehrere Regionen, geteilte Gegenüberstellung, Medienlager als Blasen, „Wer berichtet?“ als Kreise je Bubble – mit Übergängen (Schieben, Zoom, Wischen, Iris, Schub, Teilen, Blende), Kamerafahrt und Schwebstaub. Die KI wählt nur Bausteine und Daten; jede Zahl muss im Material stehen (Sitzzahlen im selben Satz wie die Partei), Zitate und Textstellen wörtlich, Textaussagen laufen durch die Belegprüfung, Erfundenes fällt mit Grund weg (etwa 5–8 Cent je Storyboard). **Videoskript bearbeiten:** alle Szenen mit Vorschau, gesprochener Text und Folientexte (Titel, Kernzahl, Aussage, Urheber, Balken, Behauptung/Begründung, offene Punkte) sowie je Abschnitt, ob eine Faktenkarte oder großer Text erscheint (`app/creator/video.py`, `/creator/{id}/video`).
- Kostenangebot mit Modellwahl wie bei Analysen; mit Sonnet etwa 3–4 Cent inkl. Prüfung. Code: `app/creator/`, API `/creator`.

### Grafiken zum Teilen
- „Als Bild teilen“ bei der Bubble-Abdeckung einer Story, der Zeitachse einer Themen-Analyse und der Berichterstattung über einen Akteur: PNG (1080 breit) mit Quelle und Stand, Zeilenumbruch nach Pixelbreite (`app/creator/charts.py`; `/stories/{id}/coverage.png`, `/topics/{id}/timeline.png`, `/actors/chart.png`).

### Recherche-Projekte & Quellenverzeichnis
- Bibliothek → Projekte: Ein Projekt bündelt Storys, Themen-Analysen, Dossiers, Gespräche, Studien, Akteure, Links und eigene Notizen. Hinzufügen über das Ordner-Symbol in Story, Themen-Analyse, Studie, Akteursprofil und Chat; der Recherche-Assistent kann nach Bestätigung ebenfalls Material und Notizen ablegen (`add_to_project`).
- Quellenverzeichnis auf Knopfdruck in APA 7, Harvard, DIN ISO 690, BibTeX oder RIS (Zotero/Citavi), zum Kopieren oder Teilen. Es enthält die Artikel, auf die sich die Analysen stützen, Studien (Autoren, Zeitschrift, DOI) und Links; eigene KI-Analysen sind keine zitierfähigen Quellen. Code: `app/projects/service.py`, API `/projects`.

### Akteursprofile
- Tippen auf einen Akteur in der Story (oder ein `parallax://actor/…`-Link im Chat) öffnet sein Profil für 7, 30 oder 90 Tage: Artikelzahl und Berichterstattung je Bubble, **Aussagen** (direkt und sinngemäß, mit Quelle, Datum und „prüfen →“), zugehörige Storys, oft gemeinsam genannte Akteure, dazu abgeordnetenwatch-Profil und Wikipedia-Kurzinfo.
- Aussagen bestimmt Haiku aus den Textstellen mit dem Namen; der Server prüft, dass jede Aussage wörtlich im Artikel steht. ≈ 0,2 Cent je Profil, 6 Stunden zwischengespeichert (`app/research/actors.py`, Tabelle `actor_profiles`). Chat-Werkzeug `actor_profile`.

### Belegprüfung
- Nach jeder Story- und Themen-Analyse prüft ein günstiges Modell (Standard Haiku, eigenes Tagesbudget 0,30 €) jede Aussage gegen die verlinkten Artikel: belegt, teilweise, nicht belegt oder widersprochen, jeweils mit wörtlichem Beleg-Zitat.
- Der Server kontrolliert, dass das Zitat tatsächlich im Artikel steht (leichte Abweichungen wie Beugungen ab 90 % Übereinstimmung). Erfundene Belege werden als „Beleg nicht auffindbar“ markiert.
- Zitierte Formulierungen im Framing werden ohne KI wörtlich im Artikeltext gesucht.
- **Zitierte Studien & Berichte:** Im selben Durchlauf werden Sätze, die sich auf Studien, Umfragen, Behördenberichte oder Gutachten berufen, ausgewertet (`app/research/cited.py`). Wissenschaftliche Studien werden in OpenAlex gesucht (gezielt über Autor bzw. Institution); ein Modell ordnet nur eindeutige Treffer zu. In der Story: Abschnitt „Zitierte Studien & Berichte“ mit Link zum Original und „Wiedergabe prüfen →“.
- In der App: Zusammenfassung unter dem Analyse-Stand, Prüfsiegel an jeder Aussage (Tippen zeigt Zitat und Quelle), Knopf zum Nachprüfen älterer Analysen. Kosten etwa 0,2–2 Cent je Analyse. Code: `app/verify/evidence.py`, API `POST /verify/{story|topic}/{id}`.
- Bei vielen Aussagen teilen sich die Prüfblöcke die Quelltexte per Prompt-Caching (rund 60 % günstiger); bricht ein Block an der Ausgabegrenze ab, wird er halbiert erneut geprüft.
- **Behauptung prüfen:** Nach jeder Prüfantwort wird jede Teilaussage gegen das Material geprüft, das der Assistent im Gespräch tatsächlich gelesen hat (Werkzeug-Ergebnisse, zitierte Webstellen). Unter der Antwort: „Belegprüfung: x von y Teilaussagen belegt“, aufklappbar mit Begründung. Meinungen und „nicht überprüfbar“ werden nicht geprüft (`app/verify/claims.py`, etwa 0,2 Cent).

### Datenqualität
- **Volltexte:** Feed-Volltext, dann Webseite, dann strukturierte Daten (JSON-LD, nur frei zugängliche Artikel). Bot-Sperren und Paywalls werden nicht umgangen. Der Grund für fehlende Volltexte (Paywall, Sperre, Zustimmungsseite …) wird je Artikel gespeichert; Einstellungen → System & Daten zeigt die Volltextquote je Bubble und Quellen unter 50 %.
- **Boilerplate:** Cookie- und Abo-Hinweise, Teilen-Leisten, Feedback-Floskeln und Seiten-Konfiguration werden entfernt: feste Muster plus Zeilen, die eine Quelle über mehrere Tage in vielen Artikeln wiederholt. Zustimmungsseiten statt Artikel werden verworfen.
- **Analyse-Stand:** nennt, wie viele der verwendeten Artikel nur als Teaser vorlagen; der Assistent kennt die Textart jedes Artikels und benennt eine ungleiche Datenbasis.
- **Fragmentierte Storys:** Große Storys zum selben Ereignis werden auch dann zusammengeführt, wenn sie den festen Schwellwert nicht erreichen, sofern Centroids, Hauptakteure und Binnen-Kohärenz übereinstimmen.

### Vorlesen & Audio-Briefings
- **Vorlesen** über die Sprachausgabe des Handys (kostenlos): Story, Themen-Analyse, Dossier, Artikel/Transkript und Antworten des Assistenten. Den sprechgerechten Text bereitet der Server auf (`app/speech/text.py`): ohne Links und Klammern, Abkürzungen und Einheiten ausgeschrieben, Quellen als „laut …“.
- **Player:** Mini-Player am unteren Rand, Vollansicht mit Transkript (der aktuelle Satz ist hervorgehoben, Tippen springt dorthin), Abschnitte, Tempo und Stimme. Läuft im Hintergrund weiter, mit Steuerung auf dem Sperrbildschirm und über die Kopfhörertasten. Die Stelle wird je Text gemerkt.
- **Audio-Briefings:** Ein KI-Modell schreibt zu festen Uhrzeiten (Standard 7 und 18 Uhr) oder im Stundentakt ein neutrales Sprechskript über alles seit dem letzten Briefing. Es nennt die wichtigsten Storys, Dachthemen, neue Dossier-Stände, bevorzugt Lieblingsthemen und weist auf die unterschiedlichen Darstellungen der Bubbles hin. Ohne Neuigkeiten entsteht kein Briefing.
- **Briefing-Ansicht:** Abschnitte mit Links zu den Storys. Über „Briefing für eigenen Zeitraum“ entsteht ein Briefing für 3 Stunden bis 7 Tage, mit Kostenangebot. Ist ein neues Briefing fertig, meldet die App „Dein Briefing ist bereit“.
- **Kosten:** etwa 3–4 Cent je 5-Minuten-Briefing mit Sonnet, unter 1 Cent mit Haiku. Eigenes Tagesbudget, Standard 0,15 €.

---

## Architektur

```
 Quellen: RSS/Atom · YouTube-Kanal-Feeds · MediathekViewWeb · Podcast-Feeds
        │  fetch_feeds (alle 2 Min., ETag/If-Modified-Since, je Quelle eigenes Intervall)
        ▼
 articles ─► Extraktion (trafilatura, og:image) ── Video/Audio: Titel + Beschreibung sofort
        ▼                                          └─► Transkript-Job (Container „media“)
 Anreicherung: Embedding (multilingual-e5-small), Entitäten (spaCy), SimHash-Dubletten
        ▼
 Clustering (pgvector-kNN + Entitäts-Jaccard + Zeitnähe) ─► stories
        ▼
 Scoring: Bubble-Abdeckung, Relevanz, Blindspots, Top-Storys      ─► Dossier-Matcher ─► Ticker (SSE)
        ▼
 LLM-Gateway (Budget-Guard, Kostenangebot, Verbrauchsprotokoll)
   ├─ Story-/Themen-Analysen   ├─ Dossier-Updates   └─ Dachthemen-Gruppierung
        ▼
 FastAPI (REST + SSE, Bearer-Token)  ◄──  Android-App (Kotlin/Compose) über Tailscale
```

| Schicht | Technik |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy (async), Alembic |
| Datenbank | PostgreSQL 17 + pgvector (Vektorsuche, deutsche/englische Volltextsuche) |
| Jobs | Procrastinate (Postgres-basierte Queue + Cron), Queues `default`, `llm`, `media` |
| NLP | sentence-transformers (`intfloat/multilingual-e5-small`, CPU), spaCy `de_core_news_md` / `en_core_web_md` |
| Ingestion | feedparser, httpx, trafilatura |
| Medien | Pillow (WebP-Thumbnails), yt-dlp (+ yt-dlp-ejs/deno), ffmpeg, faster-whisper (`small`, int8) |
| LLM | Anthropic SDK (Claude), strukturierte JSON-Ausgaben, adaptives Denken |
| PDF | reportlab (DejaVu-Schriften) |
| App | Kotlin, Jetpack Compose (Material 3), OkHttp, kotlinx.serialization, DataStore, Coil 3, AndroidX WebKit |
| Betrieb | Docker Compose; API nur auf dem Tailscale-Interface |

Details zu Entwurfsentscheidungen: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Repository-Struktur

```
Parallax/
├── backend/
│   ├── app/
│   │   ├── api/        REST-Endpunkte (stories, topics, dossiers, groups, sources, media, llm, library)
│   │   ├── cluster/    Clustering, Story-Merge, Dachthemen-Gruppierung (LLM)
│   │   ├── core/       Einstellungen (Umgebungsvariablen), Auth
│   │   ├── db/         Modelle, Session, Katalog-Import (seed)
│   │   ├── dossier/    Matcher (Ticker), lebende Dossier-Updates
│   │   ├── export/     PDF-Erzeugung
│   │   ├── ingest/     Feeds, Volltext, Mediathek, Feed-Erkennung
│   │   ├── jobs/       Procrastinate-App, periodische Tasks, Worker
│   │   ├── llm/        Client, Budget, Preise, Kostenangebot, Zeitpläne, Analysen
│   │   ├── media/      Vorschaubilder, Transkripte (Untertitel/yt-dlp/Whisper)
│   │   ├── nlp/        Embeddings, Entitäten, Anreicherung
│   │   └── scoring/    Abdeckung, Relevanz, Blindspots
│   ├── alembic/        Datenbank-Migrationen
│   ├── scripts/        Hilfsskripte (z. B. Quellen-Kandidaten prüfen)
│   ├── tests/          pytest
│   ├── Dockerfile
│   └── pyproject.toml
├── android/            Android-App (Gradle, Kotlin/Compose)
├── config/
│   ├── bubbles.yaml    Bubble-Definitionen (Name, Farbe, Seite)
│   └── sources.yaml    Quellenkatalog
├── deploy/
│   ├── docker-compose.yml
│   └── .env.example
└── docs/ARCHITECTURE.md
```

---

## Installation (Server)

### Voraussetzungen
- Linux-Server mit Docker + Docker Compose. Empfohlen: 8 vCPU und **mindestens 8 GB freier RAM**, wenn Whisper genutzt wird. Keine GPU nötig.
- [Tailscale](https://tailscale.com/) auf Server und Handy (die API ist nicht öffentlich erreichbar).
- Optional ein Anthropic-API-Key (ohne ihn läuft alles außer den LLM-Funktionen).

### Schritte

```bash
git clone git@github.com:Jan000/Parallax.git
cd Parallax/deploy
cp .env.example .env
# .env anpassen: POSTGRES_PASSWORD, PARALLAX_API_TOKEN (langes Zufallstoken), BIND_IP (Tailscale-IP),
#                optional ANTHROPIC_API_KEY
openssl rand -hex 32   # z. B. als API-Token

sudo docker compose build
sudo docker compose up -d
```

Beim Start führt der Dienst `migrate` die Alembic-Migrationen aus und importiert `config/*.yaml` in die Datenbank. Danach starten `api`, `worker` und `media`.

```bash
sudo docker compose ps
curl http://<BIND_IP>:8100/health
T=$(grep PARALLAX_API_TOKEN .env | cut -d= -f2)
curl -H "Authorization: Bearer $T" http://<BIND_IP>:8100/stats
```

Die ersten Storys erscheinen nach wenigen Minuten. Beim ersten Start lädt der Worker die Embedding- und spaCy-Modelle; Whisper lädt sein Modell (~500 MB) erst bei der ersten Transkription, gespeichert im Volume `models`.

### Dienste

| Dienst | Aufgabe | Ressourcen |
|---|---|---|
| `db` | PostgreSQL 17 + pgvector, nur `127.0.0.1:5433` | Volume `pgdata` |
| `migrate` | Migrationen + Katalog-Import, beendet sich danach | – |
| `api` | FastAPI auf `${BIND_IP}:8100` | – |
| `worker` | Queues `default` + `llm` (Abruf, NLP, Clustering, LLM-Jobs, Vorschaubilder) | Volume `models`, `media` |
| `media` | Queue `media` (yt-dlp, ffmpeg, Whisper), genau ein Job gleichzeitig | `mem_limit 2500m`, 3 CPUs |
| `backup` | tägliches `pg_dump` nach `deploy/backups/` (Uhrzeit/Frist in der App), Sofort-Backup per App | `mem_limit 512m` |

---

## Android-App

- **Voraussetzungen:** Android Studio bzw. Android SDK, JDK 21; Gerät ab Android 10 (minSdk 29).
- **Bauen:**
  ```bash
  cd android
  ./gradlew assembleDebug
  adb install -r app/build/outputs/apk/debug/app-debug.apk
  ```
- **Einrichten:** In der App unter **Einstellungen → Server** die URL (z. B. `http://100.x.y.z:8100`) und das API-Token eintragen, dann „Testen“ und „Speichern“ tippen. Das Handy muss im selben Tailnet sein.

### Aufbau der App
| Bereich | Inhalt |
|---|---|
| **Überblick / Themen / Meldungen** | Startseite mit Ressorts, Dachthemen und Storys; Themen-Index; chronologische Liste + Suche |
| **Story** | Bubble-Abdeckung, Analyse (mit Stand), Originalquellen je Bubble mit Bildern und Medienkennzeichnung |
| **Dossiers** | Liste, Editor mit Trefferprobe, Lagebericht / Zeitachse / Live-Ticker |
| **Bibliothek** | Gespeichertes, Favoriten, alle Analysen, Kostenverlauf |
| **Einstellungen** | Server, Quellen, Bilder/Videos/Transkripte, Modelle & Budget, Themen-Gruppierung, Verbrauch |

---

## Konfiguration

### Umgebungsvariablen (`deploy/.env`)
| Variable | Bedeutung |
|---|---|
| `POSTGRES_PASSWORD` | Datenbank-Passwort |
| `PARALLAX_API_TOKEN` | Bearer-Token für alle API-Aufrufe (außer `/health`) |
| `BIND_IP` | IP, auf der die API lauscht (Tailscale-IP; Standard `127.0.0.1`) |
| `ANTHROPIC_API_KEY` | Optional; ohne Key bleiben LLM-Funktionen aus |
| `PARALLAX_CLUSTER_THRESHOLD` | Ähnlichkeitsschwelle fürs Clustering (Standard 0,84) |
| `PARALLAX_CLUSTER_WINDOW_HOURS` | Zeitfenster für Story-Kandidaten (Standard 72 h) |
| `PARALLAX_FETCH_CONCURRENCY` | Parallele Abrufe (Standard 8) |
| `PARALLAX_EXTRACT_FULLTEXT` | Volltext-Extraktion an/aus |

Alle `PARALLAX_*`-Variablen entsprechen den Feldern in `backend/app/core/config.py`.

### Einstellungen in der App (in der Datenbank gespeichert)
- **Modelle & Budget:** Haupt- und Fallback-Modell, Denkaufwand, Tages- und Monatsbudget in €, Warnschwelle, automatischer Analyse-Zeitplan.
- **Themen-Gruppierung:** an/aus, Modell, Zeitfenster und Takt, maximale Storys je Lauf, eigenes Tagesbudget, Dubletten-Zusammenführung und Schwelle.
- **Bilder, Videos & Transkripte:** Bilder anzeigen (je Handy), Vorschaubilder auf dem Server, YouTube-Anmeldung, YouTube-Transkripte, Whisper an/aus, Tageslimit (Minuten Audio).
- **Quellen:** aktivieren/deaktivieren, Vorschläge annehmen, hinzufügen, löschen, Whisper je Quelle.
- **Recherche-Assistent:** an/aus, Modell, Denktiefe, eigenes Tagesbudget, maximale Arbeitsschritte je Frage.
- **Audio-Briefings:** an/aus, feste Uhrzeiten oder Takt, Länge, Ressorts, Dossiers und Lieblingsthemen, Modell, eigenes Tagesbudget.

---

## Quellen & Bubbles

### Bubbles (`config/bubbles.yaml`)
| Slug | Name |
|---|---|
| `oeffentlich_rechtlich` | Öffentlich-rechtlich |
| `leitmedien_links` | Leitmedien Mitte-links |
| `leitmedien_rechts` | Leitmedien Mitte-rechts |
| `boulevard` | Privat & Boulevard |
| `alternativ_links` | Alternativ links |
| `alternativ_rechts` | Alternativ rechts |
| `international` | International |
| `primaerquelle` | Primärquellen |

Die Zuordnung ist eine frei editierbare Arbeitshypothese, keine Wertung. Zusätzlich hat jede Quelle Achsenwerte `lean_lr` (−2 … +2) und `establishment` (0 … 1).

### Quellenkatalog (`config/sources.yaml`)
```yaml
- slug: tagesschau
  name: tagesschau.de
  url: https://www.tagesschau.de
  feeds: [https://www.tagesschau.de/xml/rss2/]
  bubble: oeffentlich_rechtlich
  type: public            # public | mainstream | alternative | primary | agency
  country: DE
  language: de
  lean_lr: -0.3
  establishment: 1
  paywall: none           # none | soft | hard

# Video-/Audio-Quellen
- {slug: yt_tagesschau, kind: youtube, feeds: ["https://www.youtube.com/feeds/videos.xml?channel_id=UC5NOEUbkLheQcaaRldYW5GA"], ...}
- {slug: mt_tagesthemen, kind: mediathek, transcribe: true,
   media_config: {queries: [{topic: tagesthemen, channel: ARD}], min_duration: 900}, ...}
- {slug: pod_lage, kind: podcast, transcribe: true, feeds: [...], ...}

# suggest: true → startet inaktiv als Vorschlag in der App
```

- `kind`: `rss` (Standard), `youtube`, `mediathek` (MediathekViewWeb-Abfrage), `podcast`.
- `transcribe: true` erlaubt Whisper, wenn keine Untertitel vorliegen.
- Der Import legt nur **fehlende** Quellen an, in der App gemachte Änderungen bleiben erhalten. `python -m app.db.seed --sync` überschreibt die Metadaten mit dem YAML-Stand.
- Neue Kandidaten prüfen (Erreichbarkeit, aktuelle Einträge, Bilder/Medien):
  ```bash
  sudo docker compose run --rm --no-deps -T -v $PWD/../backend:/srv api python -m scripts.check_candidates > ok.json
  ```

Staatsmedien unter EU-Sanktionen (RT, Sputnik) werden nicht aufgenommen.

---

## Medien: Bilder, Videos, Transkripte

### Vorschaubilder
- Die Bildquelle ist entweder der Feed (`media:content`, `media:thumbnail`, `enclosure`) oder das `og:image` der Artikelseite.
- Der Job `media_thumbs` lädt jedes Bild einmal, verkleinert es auf 480 px (WebP, ~30 KB) und legt es unter `/data/media/thumbs` ab.
- Ausgeliefert wird über `GET /media/thumb/{article_id}` (mit Token). Nach 30 Tagen räumt der Server die Bilder auf.
- Die App lädt Bilder nur vom eigenen Server: schnell und datensparsam, und die Verlage sehen die Zugriffe nicht.

### Videos & Podcasts
1. Ein neuer Beitrag erscheint sofort mit **Titel + Beschreibung** und wird darüber Storys zugeordnet.
2. Der Job `transcribe` (Container `media`, alle 10 Min.) ergänzt das Transkript:
   - **Mediathek:** Untertitel (TTML/VTT) der Sender.
   - **YouTube:** genau eine Untertitelspur je Video (manuell vor automatisch, keine Übersetzungen) über yt-dlp mit Google-Cookies, gedrosselt auf 6 Videos je Lauf.
   - **Whisper** (`faster-whisper small`, int8, 3 Threads), wenn keine Untertitel vorliegen und die Quelle `transcribe: true` hat: Die Datei wird in 10-Minuten-Stücken direkt vom Stream verarbeitet, maximal 120 Minuten je Beitrag, mit Tageslimit (Standard 180 Min.).
3. Danach berechnet der normale Worker Embedding und Entitäten neu (Status `reenrich`), die Story-Zuordnung bleibt.

### YouTube-Anmeldung
YouTube sperrt Server-IPs für Untertitel („Sign in to confirm you're not a bot“). Deshalb:
1. In der App **Einstellungen → Bilder, Videos & Transkripte → Mit Google anmelden** öffnen. Am besten ein Zweitkonto verwenden.
2. Nach der Anmeldung **Übertragen** tippen. Die App sendet die Cookies an `PUT /settings/youtube/cookies`. Der Server speichert sie nur als Datei (`/data/media/secrets`, Rechte 600, nie in DB/Logs) und prüft sie sofort mit einem Testvideo. Danach beendet die App die Sitzung im WebView, damit YouTube die Cookies nicht rotiert.
3. Läuft die Anmeldung ab, setzt der Server den Status auf „abgelaufen“. Die App zeigt dann einen Hinweis mit „Neu anmelden“; bis dahin bleiben YouTube-Videos bei Titel + Beschreibung.
4. Alternative: eine `cookies.txt` (Netscape-Format) aus einem Desktop-Browser per Dateiauswahl hochladen.

---

## LLM, Kosten & Budget

- **Anbieter:** Anthropic Claude (Haiku/Sonnet/Opus; Modell je Funktion wählbar).
- **Budget-Guard:**
  - Unterhalb der Warnschwelle wird das Hauptmodell verwendet, darüber das Fallback-Modell.
  - Beim Tages- oder Monatslimit gibt es keinen Aufruf mehr.
  - Die Gruppierung hat ein **eigenes Tagesbudget**.
- **Kostenangebot** vor manuellen Analysen (Schätzung aus bisherigen Aufrufen je Zweck/Modell/Tiefe).
- **Protokoll** jedes Aufrufs in `llm_usage` (Modell, Tokens, Kosten, Zweck, Bezug); in der App unter „Verbrauch“ und „Bibliothek“.
- **Kostenarm durch:**
  - Analysen nur für relevante Storys (≥ 3 Quellen, ≥ 2 Bubbles)
  - gekürzte Eingaben
  - Delta-Updates bei Dossiers
  - Prompt-Caching
- **Erfahrungswerte:**

  | Funktion | Kosten |
  |---|---|
  | Gruppierungslauf (Haiku) | 0,5–1 ct |
  | Dossier-Update (Haiku) | ~1 ct |
  | Story-Analyse | je nach Modell 1–10 ct |

---

## Hintergrund-Jobs

| Job | Takt | Queue | Aufgabe |
|---|---|---|---|
| `fetch_feeds` | alle 2 Min. | default | Fällige Quellen abrufen (RSS, YouTube, Mediathek, Podcasts) |
| `process_articles` | jede Min. | default | Volltext + Aufmacherbild extrahieren |
| `enrich_cluster` | jede Min. | default | Embeddings, Entitäten, Dubletten, Clustering, Dossier-Matching |
| `rank_top` | alle 15 Min. | default | Relevanz, Top-Storys, Dachthemen-Statistik |
| `merge_stories` | stündlich | default | Zusammengehörige Storys zusammenführen |
| `analyze_stories` | alle 10 Min. | default → llm | Zeitplan prüfen: automatische Analysen, Gruppierung, Dossier-Updates |
| `media_thumbs` | alle 2 Min. | default | Vorschaubilder laden/verkleinern |
| `media_cleanup` | täglich 04:23 | default | Alte Vorschaubilder löschen |
| `transcribe` | alle 10 Min. | media | Untertitel / Whisper |

---

## API-Referenz

Alle Endpunkte außer `/health` erwarten `Authorization: Bearer <PARALLAX_API_TOKEN>`. Die interaktive Dokumentation liegt unter `http://<BIND_IP>:8100/docs`.

| Bereich | Endpunkte |
|---|---|
| Storys | `GET /stories` (Filter, Suche, Cursor), `GET /stories/{id}`, `GET /stories/{id}/analyze/preview`, `POST /stories/{id}/analyze`, `GET /stories/{id}/export.pdf` |
| Startseite | `GET /overview`, `GET /groups`, `GET /groups/{id}`, `POST /grouping/run`, `GET/PUT /settings/grouping` |
| Themen | `GET /topics`, `GET /topics/{id}`, `POST /topics/preview`, `POST /topics`, `GET /topics/depths`, `GET /topics/suggestions`, `GET /topics/{id}/export.pdf` |
| Dossiers | `GET/POST /dossiers`, `GET/PATCH/DELETE /dossiers/{id}`, `POST /dossiers/test-match`, `GET /dossiers/{id}/ticker`, `GET /stream/ticker` (SSE), `GET /dossiers/{id}/update/preview`, `POST /dossiers/{id}/update`, `GET /dossiers/{id}/export.pdf` |
| Quellen | `GET /bubbles`, `GET /sources`, `POST /sources`, `PATCH/DELETE /sources/{id}`, `GET /sources/discover?url=`, `POST /sources/add` |
| Medien | `GET /media/thumb/{article_id}`, `GET /articles/{id}/text`, `GET/PUT /settings/media`, `PUT/DELETE /settings/youtube/cookies` |
| Studien | `GET /studies?q=&fulltext_only=`, `GET /studies/{id}`, `GET /studies/{id}/file` |
| Recherche | `GET/POST /chat/sessions`, `GET/DELETE /chat/sessions/{id}`, `POST /chat/sessions/{id}/messages` (SSE), `POST /chat/actions/{id}` (SSE, bestätigen/ablehnen), `GET /chat/sessions/{id}/export.pdf`, `GET/PUT /settings/chat` |
| Vorlesen & Briefings | `GET /speech/{story,topic,dossier,article}/{id}`, `POST /speech/text`, `GET /briefings`, `GET/DELETE /briefings/{id}`, `POST /briefings/{id}/heard`, `POST /briefings/preview`, `POST /briefings`, `GET/PUT /settings/briefings` |
| Bibliothek | `PUT/DELETE /saved/{story_id}`, `GET/POST /favorites`, `PATCH/DELETE /favorites/{id}`, `GET /analyses` |
| LLM & Kosten | `GET/PUT /settings/llm`, `GET /llm/models`, `GET /llm/auto`, `GET /llm/progress`, `POST /thinking/translate`, `GET /usage`, `GET /usage/history` |
| System | `GET /health`, `GET /stats`, `GET /system/status`, `PUT /settings/system`, `POST /system/backup`, `POST /system/retention`, `GET /notifications`, `PUT /dossiers/{id}/notify`, `PUT/DELETE /sources/{id}/login` |

---

## Betrieb & Wartung

```bash
cd deploy
sudo docker compose logs -f worker            # Logs
sudo docker compose logs -f media
sudo docker stats --no-stream                 # Speicher/CPU

# Update einspielen (vorher prüfen, dass keine LLM-Jobs laufen)
sudo docker compose exec -T db psql -U parallax -d parallax -tAc \
  "select count(*) from procrastinate_jobs where status='doing' and queue_name='llm'"
git pull && sudo docker compose build && sudo docker compose up -d

# Backups: automatisch täglich (Container „backup“) nach deploy/backups/ (nur root lesbar, Frist in der App)
sudo ls -la backups/
sudo cat backups/last.json
# Wiederherstellen
sudo docker compose exec -T db pg_restore -U parallax -d parallax --clean < backups/parallax_YYYY-MM-DD_HHMM.dump
```

**Datenaufbewahrung** (täglich 4:40 Uhr, Fristen unter *Einstellungen → System & Daten*): Volltexte älterer Artikel werden geleert (Standard: nach 180 Tagen). Titel, Teaser, Embeddings, Story-Zuordnung und Analysen bleiben erhalten. Alte Briefings (90 Tage) und erledigte Hintergrund-Jobs (14 Tage) werden gelöscht. Übrig gebliebene Transkriptions-Arbeitsdateien räumt der Medien-Container nach 6 Stunden weg.

**Systemstatus** in der App (*Einstellungen → System & Daten*): Datenbankgröße, Artikel- und Story-Zahlen, Warteschlangen, fehlgeschlagene Jobs der letzten 24 Stunden, Quellen mit Abruffehlern, Speicher, Backups.

**Abo-Quellen:** Im Quellen-Dialog führt „Abo-Login …“ zur Anmeldeseite der Quelle. Die App überträgt die Login-Cookies an den Server. Sie liegen dort als Datei unter `/data/media/secrets/sources/<id>.txt` (chmod 600, nie in Datenbank, Logs oder Git). Der Server prüft die Anmeldung sofort an einem aktuellen Artikel und ruft danach Volltexte mit Login ab. Alternativ funktioniert weiterhin ein Cookie-Header aus `.env` (`PARALLAX_CRED_<REF>`).

**Benachrichtigungen:** Die App fragt alle 30 Minuten `GET /notifications` ab. Sie meldet fertige Briefings und neue Stände von Dossiers, bei denen im Menü „Bei neuem Stand benachrichtigen“ aktiv ist.

**Hinweise zu Ressourcen:**
- Der Worker belegt mit den NLP-Modellen ~1,5–2 GB, der Media-Container während Whisper bis ~2 GB (hart begrenzt auf 2,5 GB).
- Große Downloads/Modelle nie nach `/tmp` legen, wenn es ein tmpfs ist; dafür sind die Volumes `models` und `media` da.
- Vorschaubilder brauchen etwa 2–3 GB für 30 Tage.

**Fehlersuche:**
- *Quelle rot:* Fehlermeldung in der App (Quelle antippen) bzw. `sources.health`.
- *YouTube „abgelaufen“:* in der App neu anmelden.
- *Keine Analysen:* API-Key gesetzt? Budget erschöpft? Unter „Verbrauch“ und „Modelle & Budget“ prüfen.

---

## Entwicklung & Tests

```bash
cd deploy
# Tests im Container (mit aktuellem Quellcode gemountet)
sudo docker compose run --rm --no-deps -T -v $PWD/../backend:/srv migrate pytest -q tests

# Neue Migration
sudo docker compose run --rm --no-deps -T -v $PWD/../backend:/srv migrate alembic revision -m "beschreibung"
```

Die Tests decken unter anderem ab:
- Feed- und Medien-Parsing
- Untertitel-Bereinigung (VTT/TTML)
- Feed-Erkennung
- Mediathek-Abfragen
- Clustering-Hilfen
- Dossier-Matching
- Gruppierungsplanung
- Zeitpläne und Budget

LLM-Aufrufe werden in den Tests nicht ausgeführt.

**App:**
- `cd android && ./gradlew assembleDebug`
- Kotlin-Modelle verwenden SnakeCase-JSON (`ApiJson`, `explicitNulls = false`).
- Feldnamen mit Ziffern brauchen `@SerialName`.

---

## Datenschutz & Sicherheit

- Die API ist **nur im Tailnet** erreichbar und durch ein Bearer-Token geschützt. Postgres lauscht nur auf localhost.
- **Geheimnisse gehören nie ins Repository:**
  - `deploy/.env`
  - `android/local.properties`
  - YouTube-Cookies, die nur auf dem Volume `media` liegen
- Bilder werden über den eigenen Server geladen: Dritte sehen keine Zugriffe vom Handy.
- Für YouTube empfiehlt sich ein **Zweitkonto**. Die Abrufe sind gedrosselt, trotzdem kann Google ein Konto einschränken.
- Parallax ist ein privates Lese- und Analysewerkzeug. Volltexte und Transkripte dienen nur der eigenen Auswertung und werden nicht veröffentlicht.

---

## Roadmap

- [x] Phasen 0–5: Ingestion, Clustering, Bubble-Scoring, Analysen, Themen, Bibliothek, PDF, Dossiers mit Live-Ticker
- [x] Startseite mit Dachthemen, Themen-Index, Analyse-Stand überall
- [x] Phase 7: mehr Quellen, Quellenverwaltung, Bilder, Videos/Podcasts mit Transkripten
- [x] Phase 8: **Recherche-Chatbot**. Greift auf Artikel, Storys, Analysen und Dossiers zu. Analysen stößt er nur nach Bestätigung mit Kostenangebot an. Er kann PDFs erzeugen und streamt seine Antworten.
- [x] Phase 9: **Sprachausgabe** über die Handy-TTS (Hintergrund, Sperrbildschirm) und **Audio-Briefings** (täglich, stündlich oder für einen eigenen Zeitraum, mit Transkript)
- [x] Phase 6: Härtung (automatische Backups, Datenaufbewahrung, Abo-Login je Quelle, Systemstatus, Dossier-Benachrichtigungen)
- [x] Wissenschaftliche Studien im Recherche-Assistenten (OpenAlex, Europe PMC, CORE) mit dauerhaftem Studien-Archiv

### Ausbau zum Recherche- und Aufklärungswerkzeug für alle (Stand 06.12.2026)

Zielgruppen: Studierende, Privatnutzer, Creator, die über Politik aufklären. Reihenfolge: Stufe 1 → 2 → 3.

**Stufe 1: Recherche-Qualität**
- [x] A4 **Belegprüfung:** Jede Aussage einer Analyse wird im verlinkten Quelltext gesucht; nicht belegte Aussagen werden markiert.
- [x] A1 **„Behauptung prüfen“:** Aussage eingeben → Artikel, Studien, amtliche Zahlen und Faktenchecks durchsuchen → Einstufung (belegt / teilweise / umstritten / widerlegt / unklar) mit Belegen und Evidenzstärke.
- [x] A2 **Primärquellen:** Eurostat, abgeordnetenwatch (Abstimmungen, Abgeordnete), Wikipedia (Hintergrund), Webseiten/PDFs lesen. Destatis-Werte und Bundestag-DIP sind eingebaut, brauchen aber Zugangsdaten (`DESTATIS_USER`/`DESTATIS_PASSWORD`, `DIP_API_KEY`). Offen: Bundesagentur für Arbeit, Wahlergebnisse, Parteiprogramme.
- [x] A3 **Faktenchecks:** tagesschau Faktenfinder (eigener Feed), CORRECTIV und Mimikama (Suche), optional Google Fact Check Tools (`GOOGLE_FACTCHECK_API_KEY`).
- [x] A5 **Evidenzstufen** bei Studien (Meta-Analyse > Experiment > Beobachtung > Meinung) und Werkzeug „Forschungsstand“ (Konsens/Widersprüche).
- [x] A6 **Studien in Story-Analysen:** Wird in Artikeln „eine Studie“ zitiert, das Original suchen und die Wiedergabe prüfen.
- [x] A7 **Akteursprofile:** Wer hat wann was gesagt (Personen, Parteien), belegt mit Zitaten.

**Stufe 2: Themenaufarbeitung und Ausgaben**
- [x] B8 **Recherche-Projekte:** Chats, Storys, Studien, Zahlen und Notizen je Thema bündeln.
- [x] B9 **Für Studierende:** Quellenverzeichnis (APA, Harvard, DIN), Export für Zotero (BibTeX/RIS), Gliederungshilfe und Medienkompetenz-Erklärung (in „Verstehen“).
- [x] B10 **Creator-Modus:** Sprechskript 30/60/90 s aus belegten Fakten, teilbare Karten (belegt/umstritten) mit Quellen, Quellenblatt für die Videobeschreibung, Neutralitätscheck des eigenen Skripts.
- [x] B10b **Creator-Modus einsatzfähig:** zweite Belegprüfung des Skripts, Längenkontrolle, Carousel in 9:16/4:5/Overlay mit Urteils- und Zahlenkarten, Creator-Profil, Bearbeiten mit erneuter Prüfung, Teleprompter, Ablaufplan/SRT, Texte je Plattform, Varianten und Nachbesserung, „Meine Videos“, Hinweis bei Überholung.
- [x] B10c **Animiertes Video:** lokal gerendertes MP4 (9:16, 4:5, 1:1, 16:9) aus Skript und Karten (Skia, Piper-Stimme mit Wortzeiten, ffmpeg), Videoskript-Editor mit Szenenvorschau; optional zweistufiges KI-Storyboard mit 18 geprüften, animierten Grafik-Bausteinen und Übergängen.
- [x] B11 **Erklärstufen** (einfach / Standard / Experte), Begriffsglossar, „Was bisher geschah“.
- [x] B12 **Grafiken:** Bubble-Abdeckung, Zeitachsen, Statistik-Diagramme als Bild exportierbar.

### Einblicke: Auswertungen über den gesamten Datenbestand (Stand 13.12.2026)

Feed-Tab „Einblicke“. Grundsatz: nur Mengen und Unterschiede zeigen, keine Wertung von Quellen. Wo nicht anders genannt ohne KI-Kosten (reines SQL).
- [x] E1 **Aufmerksamkeit je Bubble (Heatmap):** Dachthemen × Bubbles, Anteil an der eigenen Berichterstattung im Vergleich zum ungewichteten Bubble-Durchschnitt (geglättet), Filter nach Ressort und Zeitraum. Dasselbe für Personen bzw. alle erkannten Namen.
- [ ] E2 **Reaktionszeit:** Zeit vom ersten Artikel einer Story bis zum ersten Artikel jeder Bubble; Median je Bubble/Quelle, Zeitstrahl je Story.
- [ ] E3 **Themenverlauf je Bubble:** Linie pro Bubble und Dachthema über die Zeit (wann verliert welche Bubble das Interesse, wann kommt ein Thema wieder hoch). Für Themenseite und Dossier.
- [ ] E4 **Wortwahl je Bubble:** in denselben Storys auffällig häufigere Begriffe je Bubble (Log-Odds über Überschriften/Vorspann), nur Begriffe zeigen, keine Wertung. Ergänzt das KI-Framing kostenlos.
- [x] E5 **Akteure:** Netzwerk der Ko-Nennungen (bis 100 Namen; Verbindungen nur, wenn zwei Namen deutlich öfter gemeinsam vorkommen als zufällig zu erwarten, daher je Knoten unterschiedlich viele; kräftebasiertes Layout; Vollbild mit Pinch-Zoom, Verschieben, Doppeltippen, Auswahl mit stärksten Verbindungen; beim Herauszoomen bleiben nur die wichtigsten Namen) und Sichtbarkeit je Bubble relativ (‰ der Artikel der Bubble). Offen: Entitätstypen (Person/Ort/Organisation) aus spaCy speichern statt Heuristik (kostenlos); Namen per KI vereinheitlichen (Netanyahu/Netanjahu, Saxony-Anhalt, „Deutschen Bundestag“) und Satzbruchstücke aussortieren; Beziehungen per KI benennen (z. B. „Koalitionspartner“, „Kandidat bei“) mit belegenden Artikeln aus der DB; Ko-Nennung im selben Satz statt im selben Artikel (kostenlos, genauer).
- [ ] E6 **Nachrichtenlandschaft als Karte:** Story-Embeddings in 2D (z. B. UMAP), eingefärbt nach stärkster Bubble-Abdeckung; Themeninseln und Blindspots sichtbar.
- [ ] E7 **Quellen-Nähe aus den Daten:** welche Quellen greifen dieselben Storys auf (Jaccard), Gruppierung als internes Werkzeug zum Abgleich mit der Bubble-Einordnung und für Grenzfälle.
- [ ] E8 **Aufkommende Themen:** plötzlicher Anstieg von Storys/Entitäten → Benachrichtigung, bevor ein Dachthema entsteht.
- [ ] E9 **Wochenbilanz** (wenig KI-Kosten): Kennzahlen aus E1–E3 per SQL, KI formuliert nur den Text (Cent-Bereich je Woche).
- [ ] E10 **Eigene Lesebilanz:** geöffnete Storys/Artikel je Bubble im Vergleich zum Angebot (dafür Öffnungen lokal bzw. auf dem eigenen Server mitzählen).
- [ ] E11 Einblicke als Bild teilen (PNG wie die Story-Abdeckung).

**Stufe 3: Öffnung für alle (erst nach eigener Entscheidung und Plan)**
- [ ] C13 Web-App (iPhone, Laptop) zusätzlich zur Android-App.
- [ ] C14 Mehrere Nutzer: Konten, Budgets, gemeinsame Nutzung von Analysen.
- [ ] C15 Rechtliche Klärung vor Öffnung: Leistungsschutzrecht/Urheberrecht (nur Ausschnitte + Links), Impressum, DSGVO, Haftung für KI-Inhalte.
- [ ] C16 Transparenz: Bubble-Zuordnung öffentlich begründen, Ausgewogenheit der Quellenauswahl selbst prüfen.

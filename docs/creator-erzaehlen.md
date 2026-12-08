# Creator-Videos: Erzählweise und Bildsprache

Grundlage für die Skript- und Storyboard-Prompts (`backend/app/creator/generate.py`, `longform.py`, `storyboard.py`).
Stand: Dezember 2026.

## Untersuchte Videos

31 deutschsprachige Erklärvideos (28 mit Transkript, alle mit Vorschaubildern alle ~10 s; 1–44 Minuten):
Simplicissimus (6), Der Dunkle Parabelritter (5), MrWissen2go (5), Dinge Erklärt – Kurzgesagt (4), simpleclub (3),
explainity (2), ZDFheute xplained, WDR neuneinhalb, phoenix „Politik in zwei Minuten“, tagesschau-Shorts (3).

| Kanal | Wörter/Min. | Ø Wörter/Satz | Anteil Fragesätze | Ziffern je 100 Wörter |
|---|---|---|---|---|
| Simplicissimus | 123–146 | 9,4–12,9 | 0,4–3,6 % | 1,1–4,6 |
| MrWissen2go | 160–174 | 14,7–15,2 | 5–8 % | 2,7–7,1 |
| Kurzgesagt DE | 114–133 | 10,5–13,8 | 3–7,5 % | 3,3–6,9 |
| Parabelritter (Meinung) | 173–190 | 9,9–18 | 8–19 % | 0,5–1,7 |
| tagesschau-Shorts | 105–147 | 11,3–14,4 | 0–6 % | 3,8–10,5 |

Parabelritter ist ein Meinungsformat (Satire, Wertungen) – übernommen wird nur Tempo/Rhythmus, nicht die Haltung.

## Erzählmuster (übernommen)

1. **Einstieg als Szene im Präsens** – „Der Bundeskanzler sitzt auf der Rückbank einer schwarzen S-Klasse.“,
   „Das ist Albanien, ein kleiner Gebirgsstaat …“, „Das hier ist Manöver Red Storm Bravo.“ Kein Gruß, kein „In diesem Video“.
   Shorts: erster Satz = Befund mit Zahl („Ich bin depressiv. Das sagt jeder vierte Jugendliche …“).
2. **Leitfragen** direkt nach der Szene, meist drei: „Aber wie genau würde das ablaufen? Wie gut sind wir vorbereitet? Und
   warum könnte ausgerechnet die Deutsche Bahn zum Problem werden?“ – oder als Ankündigung „Das ist die Geschichte von …“.
3. **Transparenz** als Stilmittel: „Was wir wissen, stammt aus Medienberichten und vom BKA selbst.“, „Wie, wo und ob …,
   ist unmöglich vorherzusagen.“ Simplicissimus korrigiert Fehler sogar in den Kapitelmarken.
4. **Kapitel** mit Titel („Kapitel 2: Das Schleyer-Debakel“), jedes mit eigener Frage; Rückblenden als eigenes Kapitel,
   chronologisch im Präsens erzählt, mit Namen, Alter, Datum.
5. **Spannung ohne Alarm**: Widersprüche („Einerseits … Andererseits … Wie passt das zusammen?“), offene Fragen, kurze
   Wendepunkt-Sätze. Rhetorische Fragen sparsam (Simplicissimus < 4 %).
6. **Konkret**: Personen mit Namen und Funktion, Orte, Zahlen mit Bezug („Bei ihrer Gründung 1951 … 27 Beamte. Heute über 650.“).
7. **Schluss**: zurück zur Leitfrage, Einordnung in einem größeren Zusammenhang, kurzer letzter Satz.

## Bildsprache (übernommen)

- Echte Fotos statt Text: Personen beim ersten Auftreten (Bauchbinde „Name (Partei)“ bei MrWissen2go; ausgeschnittenes
  S/W-Porträt mit Reißkante bei Simplicissimus), Orte und Gebäude bildfüllend mit langsamer Kamerafahrt.
- Collage: Papier, Klebestreifen, Raster im Hintergrund, Akzentfarbe sparsam; Kapiteltafeln.
- Daten: Säulen/Balken mit großen Zahlen, Zeitstrahl mit Fähnchen, Karten mit markierten Regionen, Textstellen mit Marker.
- Transparenzhinweise im Bild (Simplicissimus: „Fiktives Zitat“, „Teilweise übersetzter Artikel“) → bei uns Bildnachweis
  und Quelle direkt am Bild.
- Etwa alle 3–5 Sekunden ein neues Bild; Wechsel von Foto → Grafik → Kernsatz.

## Bilder: Quellen und Regeln

- **Personen**: Wikidata-Standardbild (P18) → Wikimedia Commons. Für alle Personen dieselbe Regel (keine ausgesuchten Fotos).
- **Orte/Themen**: Suche auf Wikimedia Commons, optional Pexels (`PEXELS_API_KEY` in `deploy/.env`, Pexels-Lizenz,
  200 Anfragen/Stunde). Ein Bildmodell (Haiku) wählt das passende Foto bzw. verwirft alle (Werbung, Wahlplakate,
  bloßstellende Aufnahmen …).
- **Lizenzen**: nur gemeinfrei/CC0, CC BY, CC BY-SA, Pexels-Lizenz. Nachweis im Video am Bild und in der Beschreibung.
- **Parteien**: reale Parteifarben und Sitzordnung (`creator/parties.py`), nie von der KI gewählt.

## Länge

Frei wählbar von 20 s bis 25 min. Bis 2:30 ein Aufruf (wie bisher), ab 2:30 Langform: Exposé → Kapitel parallel, Material
um Auszüge aus den Quelltexten ergänzt (ungeprüft markiert, die Belegprüfung prüft jede Aussage dagegen).
Sprechtempo 2,4 Wörter/s (≈ 144/min, wie Simplicissimus). Reicht das Material nicht, wird das Video kürzer.

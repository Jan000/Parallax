package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Creator-Modus (Server: app/creator/generate.py, app/api/creator.py). */
@Serializable
data class CreatorIn(val kind: String, val refId: Long, val seconds: Int, val tone: String, val ownScript: String?, val model: String?, val overrideBudget: Boolean)

/** Stand eines Material-Teils (Story-/Themen-Analyse, Gespräch). */
@Serializable
data class CreatorBasis(
    val kind: String = "", val id: Long = 0, val analyzedAt: String? = null, val model: String? = null,
    val newArticles: Int = 0, val newSources: Int = 0, val newerAnalysis: Boolean = false, val articles: Int = 0, val sources: Int = 0,
)

@Serializable
data class CreatorPreview(
    val title: String = "", val sources: Int = 0, val defaultModel: String = "", val quotes: List<Quote> = emptyList(),
    val apiKeyConfigured: Boolean = true, val basis: List<CreatorBasis> = emptyList(),
    // Langform (ab 2:30): Zahl der Kapitel, Umfang des Materials, Hinweis, wenn es für die Länge eher dünn ist
    val long: Boolean = false, val chapters: Int = 0, val materialChars: Int = 0, val materialThin: Boolean = false,
)

/** Kapitel eines langen Videos (Titel wird im Video eingeblendet). */
@Serializable
data class CreatorChapter(val title: String = "", val question: String = "")

@Serializable
data class CreatorChapterIn(val title: String, val question: String)

@Serializable
data class CreatorSegment(val text: String = "", val refs: List<String> = emptyList(), val card: Int? = null, val chapter: Int? = null)

/** Abschnitt des Ablaufplans (Sekunden ab Videostart, einzublendende Karte 1 …). */
@Serializable
data class CreatorPlanRow(val part: String = "", val text: String = "", val start: Double = 0.0, val end: Double = 0.0, val card: Int? = null, val chapter: Int? = null)

@Serializable
data class CreatorPlatforms(val tiktok: String = "", val instagram: String = "", val youtube: String = "", val pinned: String = "")

/** Eigene Fassung (PUT /creator/{id}); ohne Defaults, damit alles gesendet wird. */
@Serializable
data class CreatorSegmentIn(val text: String, val refs: List<String>, val card: Int?, val chapter: Int?)

@Serializable
data class CreatorCardIn(val text: String, val status: String, val by: String, val refs: List<String>, val big: String, val bars: List<CreatorBar>)

@Serializable
data class CreatorEditIn(
    val title: String, val hook: String, val segments: List<CreatorSegmentIn>, val outro: String,
    val cards: List<CreatorCardIn>, val openPoints: List<String>, val hashtags: List<String>,
    val hookVariants: List<String>, val titleVariants: List<String>,
    // Videoskript: Folientexte der Urteilsszene, selbst festgelegte Kartenzuordnung (null = unverändert)
    val verdictClaim: String?, val verdictSummary: String?, val videoCardsManual: Boolean?,
    val chapters: List<CreatorChapterIn>?,
)

@Serializable
data class CreatorReviseIn(val target: String, val action: String)

@Serializable
data class CreatorStatusIn(val status: String)

@Serializable
data class CreatorOutdated(val statement: String = "", val problem: String = "", val now: String = "")

/** Abgleich eines veröffentlichten Videos mit neueren Analysen (Server: app/creator/update.py). */
@Serializable
data class CreatorFreshness(val checkedAt: String? = null, val outdated: List<CreatorOutdated> = emptyList(), val correction: String = "", val foundAt: String? = null)

/** Eintrag in „Meine Videos“ (GET /creator/overview). */
@Serializable
data class CreatorSummary(
    val id: Long, val kind: String, val refId: Long, val title: String = "", val words: Int = 0, val secondsEst: Int = 0,
    val status: String = "draft", val publishedAt: String? = null, val createdAt: String? = null, val cards: Int = 0,
    val check: String? = null, val problems: Int = 0, val outdated: Int = 0, val verdict: String? = null,
)

@Serializable
data class CreatorCheckIn(val neutrality: Boolean, val overrideBudget: Boolean)

/** Ergebnis der Belegprüfung einer Aussage (null = nicht geprüft). */
@Serializable
data class CreatorCheckItem(val verdict: String = "", val note: String? = null, val quote: String? = null, val sourceAdded: String? = null)

/** Hinweis zur letzten Nachbesserung „Mit Quellen neu belegen“. */
@Serializable
data class CreatorRevision(val target: String = "", val note: String = "")

@Serializable
data class CreatorCheck(
    val status: String = "",
    val segments: List<CreatorCheckItem?> = emptyList(),
    val cards: List<CreatorCheckItem?> = emptyList(),
    val summary: Map<String, Int> = emptyMap(),
    val costEur: Double = 0.0,
)

@Serializable
data class CreatorSource(val name: String = "", val title: String? = null, val url: String? = null, val date: String? = null)

@Serializable
data class CreatorVerdict(val claim: String = "", val rating: String = "", val summary: String = "")

@Serializable
data class CreatorBar(val label: String = "", val value: Double = 0.0, val shown: String = "")

@Serializable
data class CreatorCard(
    val text: String, val status: String, val by: String = "", val refs: List<String> = emptyList(),
    val big: String = "", val bars: List<CreatorBar> = emptyList(),
)

@Serializable
data class CreatorIssue(val quote: String, val problem: String, val suggestion: String)

@Serializable
data class CreatorResult(
    val title: String = "",
    val hook: String = "",
    val segments: List<CreatorSegment> = emptyList(),
    val outro: String = "",
    val script: String = "",
    val scriptWithSources: String = "",
    val cards: List<CreatorCard> = emptyList(),
    val caveat: String = "",
    val hashtags: List<String> = emptyList(),
    val neutrality: List<CreatorIssue> = emptyList(),
    val description: String = "",
    val words: Int = 0,
    val secondsEst: Int = 0,
    val sources: Map<String, CreatorSource> = emptyMap(),
    val stand: String? = null,
    val shortened: Boolean = false,
    val check: CreatorCheck? = null,
    val verdict: CreatorVerdict? = null,
    val openPoints: List<String> = emptyList(),
    val hookVariants: List<String> = emptyList(),
    val titleVariants: List<String> = emptyList(),
    val plan: List<CreatorPlanRow> = emptyList(),
    val platforms: CreatorPlatforms? = null,
    val editedAt: String? = null,
    val lastRevision: CreatorRevision? = null,
    val chapters: List<CreatorChapter> = emptyList(),
    val length: Int? = null,
    val missingChapters: List<String> = emptyList(),
)

@Serializable
data class CreatorOut(
    val id: Long, val kind: String, val refId: Long, val result: CreatorResult? = null, val model: String? = null, val costEur: Double = 0.0,
    val createdAt: String? = null, val status: String = "draft", val publishedAt: String? = null, val freshness: CreatorFreshness? = null,
)

/** Creator-Profil (Server: /settings/creator). Ohne Defaults, damit immer alle Felder gesendet werden. */
@Serializable
data class CreatorSettings(
    val creatorHandle: String, val creatorAccent: String, val creatorFormat: String, val creatorTone: String, val creatorSeconds: Int,
    val creatorVoice: String, val creatorSpeechRate: Double,
)

/** Animiertes Video eines Formats (Server: /creator/{id}/video): none | queued | running | done | error. */
@Serializable
data class CreatorVideo(
    val status: String = "none", val format: String = "9x16", val progress: Double = 0.0, val voice: String? = null, val seconds: Double? = null,
    val size: Long? = null, val stale: Boolean = false, val error: String? = null, val finished: String? = null, val hash: String? = null,
    val story: Boolean = false,
)

@Serializable
data class CreatorVideos(val formats: List<CreatorVideo> = emptyList(), val labels: Map<String, String> = emptyMap())

@Serializable
data class CreatorVideoIn(val voice: Boolean, val fmt: String, val story: Boolean)

/** Baustein des KI-Storyboards (creator/storyboard.py). Wird so auch zum Speichern gesendet; der Server prüft erneut. */
@Serializable
data class CreatorItem(val label: String = "", val value: Double? = null, val shown: String = "", val text: String = "",
                       val image: kotlinx.serialization.json.JsonObject? = null)

@Serializable
data class CreatorBeat(
    val part: String, val at: String, val block: String, val title: String = "", val text: String = "", val value: String = "",
    val label: String = "", val by: String = "", val mark: String = "", val total: Double? = null, val needed: Double? = null, val active: Int? = null,
    val region: String = "", val card: Int? = null, val items: List<CreatorItem> = emptyList(), val refs: List<String> = emptyList(),
    val transition: String = "auto", val check: CreatorCheckItem? = null,
    // Fotos (Server: app/creator/images.py) – unverändert zurückschicken, damit gewählte Bilder erhalten bleiben
    val query: String = "", val intent: String = "", val image: kotlinx.serialization.json.JsonObject? = null,
)

@Serializable
data class CreatorDropped(val block: String? = null, val part: String? = null, val at: String? = null, val reason: String = "")

@Serializable
data class CreatorStoryboard(
    val beats: List<CreatorBeat> = emptyList(), val dropped: List<CreatorDropped> = emptyList(), val model: String? = null,
    val costEur: Double? = null, val created: String? = null, val labels: Map<String, String> = emptyMap(), val help: Map<String, String> = emptyMap(),
)

@Serializable
data class CreatorStoryboardIn(val model: String?, val overrideBudget: Boolean)

@Serializable
data class CreatorStoryboardEdit(val beats: List<CreatorBeat>)

/** Szene des Videos (Reihenfolge wie im Video) für den Skript-Editor. */
@Serializable
data class CreatorScene(
    val n: Int, val kind: String, val label: String = "", val parts: List<String> = emptyList(), val card: Int? = null,
    val start: Double = 0.0, val end: Double = 0.0, val beat: Int? = null,
)

@Serializable
data class CreatorScenes(val format: String = "9x16", val scenes: List<CreatorScene> = emptyList(), val segmentCards: List<Int?> = emptyList())

@Serializable
data class CreatorSlide(val n: Int, val type: String, val alt: String = "", val status: String? = null, val card: Int? = null)

@Serializable
data class CreatorDeck(val format: String = "9x16", val slides: List<CreatorSlide> = emptyList())

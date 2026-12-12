package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Server-Adresse + Token für den Bild-Loader (Coil), von der App beim Laden der Konfiguration gesetzt. */
object ServerAuth {
    @Volatile var base: String = ""
    @Volatile var token: String = ""
    fun url(path: String): String = base.trimEnd('/') + path
}

@Serializable
data class PreviewItem(val title: String, val publishedAt: String? = null, val imageUrl: String? = null, val mediaType: String = "text")

@Serializable
data class SourceDiscovery(
    val kind: String,
    val name: String,
    val url: String,
    val feedUrl: String,
    val language: String? = null,
    val preview: List<PreviewItem> = emptyList(),
    val existingSourceId: Int? = null,
)

@Serializable
data class AddSourceRequest(
    val feedUrl: String,
    val kind: String,
    val name: String,
    val url: String,
    val bubbleId: Int,
    val type: String,
    val language: String?,
    val transcribe: Boolean,
)

@Serializable
data class SourcePatch(val active: Boolean? = null, val transcribe: Boolean? = null, val bubbleId: Int? = null, val secondaryBubbleId: Int? = null)  // secondaryBubbleId 0 = entfernen

@Serializable
data class YoutubeStatus(
    val state: String? = null,
    val checkedAt: String? = null,
    val lastOkAt: String? = null,
    val error: String? = null,
    val cookiesPresent: Boolean = false,
)

@Serializable
data class MediaStatus(
    val transcripts: Map<String, Map<String, Int>> = emptyMap(),
    val whisperMinutesToday: Double = 0.0,
    @kotlinx.serialization.SerialName("thumbs_24h") val thumbs24h: Int = 0,
    val youtube: YoutubeStatus = YoutubeStatus(),
)

@Serializable
data class MediaSettings(
    val mediaThumbs: Boolean,
    val whisperEnabled: Boolean,
    val whisperDailyMinutes: Int,
    val youtubeTranscripts: Boolean,
    val transcribeEveryMin: Int = 10,
    val youtubePerRun: Int = 6,
    val youtubeGapS: Int = 20,
    val status: MediaStatus? = null,
)

@Serializable
data class MediaSettingsUpdate(
    val mediaThumbs: Boolean,
    val whisperEnabled: Boolean,
    val whisperDailyMinutes: Int,
    val youtubeTranscripts: Boolean,
    val transcribeEveryMin: Int,
    val youtubePerRun: Int,
    val youtubeGapS: Int,
)

@Serializable
data class ArticleText(
    val id: Long,
    val title: String,
    val sourceName: String,
    val url: String,
    val publishedAt: String? = null,
    val lead: String? = null,
    val text: String? = null,
    val mediaType: String = "text",
    val mediaUrl: String? = null,
    val durationS: Int? = null,
    val transcript: String? = null,
)

@Serializable
data class CookieResult(val ok: Boolean, val error: String? = null)

@Serializable
data class TranscriptRun(
    val startedAt: String? = null,
    val finishedAt: String? = null,
    val result: Map<String, Int> = emptyMap(),
    val youtubeThrottled: Boolean = false,
)

@Serializable
data class QueuedTranscript(
    val id: Long,
    val title: String,
    val sourceName: String,
    val kind: String,
    val mediaType: String = "video",
    val publishedAt: String? = null,
    val durationS: Int? = null,
    val reason: String,
    val etaAt: String? = null,
    val expiresAt: String? = null,
    val expiresFirst: Boolean = false,
)

@Serializable
data class DoneTranscript(
    val id: Long,
    val title: String,
    val sourceName: String,
    val kind: String,
    val source: String? = null,
    val transcribedAt: String? = null,
    val durationS: Int? = null,
)

@Serializable
data class TranscriptTiming(
    val source: String? = null,
    val kind: String,
    val count: Int,
    val avgS: Double,
    val sPerMediaMin: Double? = null,
    val mediaMin: Double = 0.0,
)

@Serializable
data class TranscriptQueue(
    val nextRunAt: String? = null,
    val runEveryMin: Int = 10,
    val lastRun: TranscriptRun? = null,
    val youtubeBlocked: String? = null,
    val youtubePerRun: Double = 0.0,
    val whisperLeftMin: Double? = null,
    val whisperUnlimited: Boolean = false,
    val pending: List<QueuedTranscript> = emptyList(),
    val recent: List<DoneTranscript> = emptyList(),
    val timing: List<TranscriptTiming> = emptyList(),
)

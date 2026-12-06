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
data class SourcePatch(val active: Boolean? = null, val transcribe: Boolean? = null, val bubbleId: Int? = null)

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
    val status: MediaStatus? = null,
)

@Serializable
data class MediaSettingsUpdate(val mediaThumbs: Boolean, val whisperEnabled: Boolean, val whisperDailyMinutes: Int, val youtubeTranscripts: Boolean)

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

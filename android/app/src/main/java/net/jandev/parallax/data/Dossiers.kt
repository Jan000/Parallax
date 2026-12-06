package net.jandev.parallax.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

@Serializable
data class Dossier(
    val id: Long,
    val name: String,
    val description: String? = null,
    val keywords: List<String> = emptyList(),
    val entities: List<String> = emptyList(),
    val seedText: String? = null,
    val matchThreshold: Double = 0.87,
    val active: Boolean = true,
    val autoUpdate: Boolean = true,
    val updateIntervalH: Int = 24,
    val updateHour: Int = 7,
    val model: String? = null,
    val effort: String? = null,
    val maxArticles: Int = 40,
    val daysInitial: Int = 14,
    val createdAt: String? = null,
    val lastUpdateAt: String? = null,
    val lastUpdateStatus: String? = null,
    val lastUpdateDetail: String? = null,
    val nextUpdateAt: String? = null,
    val tickerTotal: Int = 0,
    @SerialName("ticker_24h") val ticker24h: Int = 0,
    val latestVersion: Int? = null,
    val latestAt: String? = null,
    val latestSummary: String? = null,
)

/** Alle Felder ohne Default (encodeDefaults=false); "" = Standard. */
@Serializable
data class DossierIn(
    val name: String,
    val description: String,
    val keywords: List<String>,
    val entities: List<String>,
    val seedText: String,
    val matchThreshold: Double,
    val active: Boolean,
    val autoUpdate: Boolean,
    val updateIntervalH: Int,
    val updateHour: Int,
    val model: String,
    val effort: String,
    val maxArticles: Int,
    val daysInitial: Int,
)

@Serializable
data class DossierVersion(
    val id: Long,
    val version: Int,
    val createdAt: String,
    val model: String,
    val trigger: String = "auto",
    val statusSummary: String,
    val changesSinceLast: List<JsonElement> = emptyList(),
    val confirmedFacts: List<JsonElement> = emptyList(),
    val contestedNarratives: List<JsonElement> = emptyList(),
    val timeline: List<JsonElement> = emptyList(),
    val openQuestions: List<String> = emptyList(),
    val newArticleCount: Int = 0,
    val costEur: Double? = null,
    val thinking: String? = null,
)

@Serializable
data class VersionInfo(val version: Int, val createdAt: String, val newArticleCount: Int = 0, val model: String, val costEur: Double? = null, val trigger: String = "auto")

@Serializable
data class DossierDetail(
    val id: Long,
    val name: String,
    val description: String? = null,
    val keywords: List<String> = emptyList(),
    val entities: List<String> = emptyList(),
    val seedText: String? = null,
    val matchThreshold: Double = 0.87,
    val active: Boolean = true,
    val autoUpdate: Boolean = true,
    val updateIntervalH: Int = 24,
    val updateHour: Int = 7,
    val notify: Boolean = false,
    val model: String? = null,
    val effort: String? = null,
    val maxArticles: Int = 40,
    val daysInitial: Int = 14,
    val lastUpdateAt: String? = null,
    val lastUpdateStatus: String? = null,
    val lastUpdateDetail: String? = null,
    val nextUpdateAt: String? = null,
    val tickerTotal: Int = 0,
    @SerialName("ticker_24h") val ticker24h: Int = 0,
    val newSinceCurrent: Int = 0,
    val current: DossierVersion? = null,
    val articles: List<TopicArticle> = emptyList(),
    val versions: List<VersionInfo> = emptyList(),
) {
    fun toInput() = DossierIn(
        name, description ?: "", keywords, entities, seedText ?: "", matchThreshold, active, autoUpdate,
        updateIntervalH, updateHour, model ?: "", effort ?: "", maxArticles, daysInitial,
    )
}

@Serializable
data class TickerItem(
    val dossierId: Long,
    val dossierName: String = "",
    val articleId: Long,
    val title: String,
    val lead: String? = null,
    val url: String,
    val sourceName: String,
    val bubbleId: Int,
    val publishedAt: String? = null,
    val matchedAt: String,
    val reason: String? = null,
    val score: Double = 0.0,
    val storyId: Long? = null,
)

@Serializable
data class TickerPage(val items: List<TickerItem>, val nextBefore: String? = null)

@Serializable
data class MatchTest(
    val keywords: List<String>,
    val entities: List<String>,
    val seedText: String,
    val name: String,
    val description: String,
    val matchThreshold: Double,
    val days: Int,
)

@Serializable
data class MatchHit(val id: Long, val title: String, val sourceName: String, val publishedAt: String? = null, val reason: String, val score: Double = 0.0, val sim: Double = 0.0)

@Serializable
data class MatchResult(val total: Int, val byReason: Map<String, Int> = emptyMap(), val sample: List<MatchHit> = emptyList(), val semanticOnly: List<MatchHit> = emptyList())

@Serializable
data class DossierPreview(
    val newArticles: Int,
    val selectedArticles: Int,
    val since: String? = null,
    val defaultModel: String,
    val quotes: List<Quote> = emptyList(),
    val creditConfigured: Boolean = false,
    val creditRemainingUsd: Double? = null,
    val budgetRemainingEur: Double = 0.0,
    val apiKeyConfigured: Boolean = true,
)

@Serializable
data class DossierUpdateRequest(val model: String, val overrideBudget: Boolean)

/** Server-Sent Events lesen (event:/data:-Zeilen); bricht beim Abbestellen des Flows die Verbindung ab. */
internal fun sseLines(client: okhttp3.OkHttpClient, req: okhttp3.Request): Flow<Pair<String, String>> = callbackFlow {
    val call = client.newBuilder().readTimeout(0, java.util.concurrent.TimeUnit.SECONDS).build().newCall(req)
    val t = Thread {
        runCatching {
            call.execute().use { r ->
                if (!r.isSuccessful) throw ApiException(r.code, errorMessage(r.code, r.body.string()))
                val src = r.body.source()
                var event = "message"
                val data = StringBuilder()
                while (isActive) {
                    val line = src.readUtf8Line() ?: break
                    when {
                        line.isEmpty() -> {
                            if (data.isNotEmpty()) trySendBlocking(event to data.toString())  // blockiert statt bei vollem Puffer zu verwerfen
                            event = "message"; data.clear()
                        }
                        line.startsWith("event:") -> event = line.substringAfter(':').trim()
                        line.startsWith("data:") -> { if (data.isNotEmpty()) data.append('\n'); data.append(line.substringAfter(':').removePrefix(" ")) }
                    }
                }
            }
        }.onFailure { if (!call.isCanceled()) close(it) }
        close()
    }
    t.isDaemon = true
    t.start()
    awaitClose { call.cancel() }
}.flowOn(Dispatchers.IO)

package net.jandev.parallax.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class Bubble(val id: Int, val slug: String, val name: String, val color: String, val description: String? = null)

@Serializable
data class Coverage(val bubbleId: Int, val coverage: Double, val sourceCount: Int, val articleCount: Int)

@Serializable
data class StoryCard(
    val id: Long,
    val headline: String,
    val originalTitle: String? = null,
    val firstSeen: String,
    val lastUpdated: String,
    val articleCount: Int,
    val sourceCount: Int,
    val bubbleCount: Int,
    val relevance: Double,
    val blindspotScore: Double,
    val isTop: Boolean,
    val coverage: List<Coverage>,
    val blindBubbleIds: List<Int>,
    val blindspotSide: String? = null,
    val hasAnalysis: Boolean,
    val topEntities: List<String> = emptyList(),
)

@Serializable
data class StoryPage(val items: List<StoryCard>, val nextCursor: String? = null)

@Serializable
data class ArticleOut(
    val id: Long,
    val title: String,
    val lead: String? = null,
    val url: String,
    val sourceId: Int,
    val sourceName: String,
    val bubbleId: Int,
    val publishedAt: String? = null,
    val isTeaserOnly: Boolean,
)

@Serializable
data class Analysis(
    val model: String,
    val createdAt: String,
    val neutralHeadline: String,
    val summary: String? = null,
    val facts: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val claims: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val opinions: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val framing: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val missingContext: String? = null,
)

@Serializable
data class StoryDetail(
    val id: Long,
    val headline: String,
    val originalTitle: String? = null,
    val firstSeen: String,
    val lastUpdated: String,
    val articleCount: Int,
    val sourceCount: Int,
    val bubbleCount: Int,
    val relevance: Double,
    val blindspotScore: Double,
    val isTop: Boolean,
    val coverage: List<Coverage>,
    val blindBubbleIds: List<Int>,
    val blindspotSide: String? = null,
    val hasAnalysis: Boolean,
    val topEntities: List<String> = emptyList(),
    val articles: List<ArticleOut>,
    val analysis: Analysis? = null,
)

@Serializable
data class Source(
    val id: Int,
    val slug: String,
    val name: String,
    val url: String,
    val country: String? = null,
    val language: String? = null,
    val type: String,
    val bubbleId: Int,
    val paywall: String,
    val subscriptionEnabled: Boolean,
    val active: Boolean,
    val healthStatus: String? = null,
    val lastError: String? = null,
    @SerialName("article_count_24h") val articleCount24h: Int = 0,
)

@Serializable
data class LlmSettings(
    val enabled: Boolean,
    val primaryModel: String,
    val fallbackModel: String,
    val effort: String,
    val dailyBudgetEur: Double,
    val monthlyBudgetEur: Double,
    val warnPct: Int,
    val topNPerDay: Int,
    val minSources: Int,
    val usdEurRate: Double = 0.92,
    val apiKeyConfigured: Boolean = false,
)

@Serializable
data class ModelInfo(val id: String, val inputUsdMtok: Double, val outputUsdMtok: Double, val estEurPerAnalysis: Double)

@Serializable
data class UsageBucket(val key: String, val calls: Int, val costEur: Double, val tokensIn: Long, val tokensOut: Long)

@Serializable
data class UsageDay(val day: String, val costEur: Double)

@Serializable
data class UsageCall(
    val ts: String,
    val model: String,
    val purpose: String,
    val refId: Long? = null,
    val status: String,
    val tokensIn: Int,
    val tokensOut: Int,
    val costEur: Double,
    val durationMs: Int? = null,
    val detail: String? = null,
)

@Serializable
data class Usage(
    val level: String,
    val spentDayEur: Double,
    val spentMonthEur: Double,
    val dailyBudgetEur: Double,
    val monthlyBudgetEur: Double,
    val dayPct: Double,
    val monthPct: Double,
    val warnPct: Int,
    val callsToday: Int,
    val byPurpose: List<UsageBucket>,
    val byModel: List<UsageBucket>,
    val daily: List<UsageDay>,
    val recent: List<UsageCall>,
)

@Serializable
data class AnalyzeResult(val status: String, val model: String? = null, val costEur: Double = 0.0, val detail: String? = null)

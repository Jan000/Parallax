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
    val creditUsd: Double? = null,
    val creditSetAt: String? = null,
    val creditWarnUsd: Double = 5.0,
    val creditRemainingUsd: Double? = null,
    val creditLow: Boolean = false,
    val creditExhausted: Boolean = false,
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
data class Credit(
    val configured: Boolean,
    val balanceUsd: Double? = null,
    val spentSinceUsd: Double = 0.0,
    val remainingUsd: Double? = null,
    val warnUsd: Double = 5.0,
    val low: Boolean = false,
    val exhausted: Boolean = false,
    val setAt: String? = null,
)

@Serializable
data class Usage(
    val credit: Credit,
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

@Serializable
data class TopicDepth(val key: String, val label: String, val description: String, val maxArticles: Int, val effort: String)

@Serializable
data class TopicRequest(val query: String, val days: Int, val depth: String)

@Serializable
data class TopicCreateRequest(val query: String, val days: Int, val depth: String, val model: String, val overrideBudget: Boolean = false)

/** Kostenangebot je Modell: Eingabe exakt gezählt, Ausgabe aus bisherigen Aufrufen, Obergrenze per max_tokens. */
@Serializable
data class Quote(
    val model: String,
    val inputTokens: Int,
    val inputExact: Boolean,
    val expectedOutputTokens: Int,
    val outputFromHistory: Boolean,
    val maxOutputTokens: Int,
    val expectedEur: Double,
    val expectedUsd: Double,
    val maxEur: Double,
    val maxUsd: Double,
    val creditOk: Boolean = true,
    val withinBudget: Boolean = true,
)

@Serializable
data class TopicPreview(
    val query: String,
    val days: Int,
    val depth: String,
    val defaultModel: String,
    val foundArticles: Int,
    val selectedArticles: Int,
    val sources: Int,
    val bubbles: Map<String, Int>,
    val teaserOnly: Int,
    val quotes: List<Quote>,
    val creditRemainingUsd: Double? = null,
    val creditConfigured: Boolean,
    val budgetRemainingEur: Double,
    val apiKeyConfigured: Boolean = true,
)

@Serializable
data class StoryPreview(
    val articles: Int,
    val defaultModel: String,
    val quotes: List<Quote>,
    val creditConfigured: Boolean,
    val creditRemainingUsd: Double? = null,
    val budgetRemainingEur: Double,
    val apiKeyConfigured: Boolean = true,
)

@Serializable
data class Suggestion(val kind: String, val label: String, val query: String, val days: Int, val sources: Int)

@Serializable
data class TopicSummary(
    val id: Long,
    val query: String,
    val days: Int,
    val depth: String,
    val model: String,
    val status: String,
    val title: String? = null,
    val costEur: Double? = null,
    val estCostEur: Double? = null,
    val createdAt: String,
    val finishedAt: String? = null,
    val error: String? = null,
)

@Serializable
data class TopicArticle(val id: Long, val title: String, val url: String, val publishedAt: String? = null, val sourceName: String, val bubbleId: Int)

@Serializable
data class TopicDetail(
    val id: Long,
    val query: String,
    val days: Int,
    val depth: String,
    val model: String,
    val status: String,
    val title: String? = null,
    val costEur: Double? = null,
    val estCostEur: Double? = null,
    val createdAt: String,
    val finishedAt: String? = null,
    val error: String? = null,
    val result: kotlinx.serialization.json.JsonObject? = null,
    val articles: List<TopicArticle> = emptyList(),
)

@Serializable
data class TopicCreated(val id: Long, val status: String, val estCostEur: Double)

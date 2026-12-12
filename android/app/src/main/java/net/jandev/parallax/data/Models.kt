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
    val isSaved: Boolean = false,
    val image: String? = null,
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
    val alsoBubbleId: Int? = null,
    val publishedAt: String? = null,
    val isTeaserOnly: Boolean,
    val inAnalysis: Boolean = false,
    val afterAnalysis: Boolean = false,
    val image: String? = null,
    val mediaType: String = "text",
    val mediaUrl: String? = null,
    val durationS: Int? = null,
    val transcript: String? = null,
)

/** Datenbasis und Aktualität einer Story-Analyse. */
@Serializable
data class AnalysisBasis(
    val articles: Int,
    val sources: Int,
    val oldest: String? = null,
    val newest: String? = null,
    val newArticles: Int = 0,
    val newSources: Int = 0,
    val notUsed: Int = 0,
    val teasers: Int = 0,
)

@Serializable
data class TopicFreshness(
    val analyzedAt: String,
    val articles: Int,
    val sources: Int,
    val oldest: String? = null,
    val newest: String? = null,
    val newArticles: Int = 0,
    val newSources: Int = 0,
    val newerAnalysisId: Long? = null,
    val teasers: Int = 0,
)

@Serializable
data class Analysis(
    val id: Long = 0,
    val model: String,
    val createdAt: String,
    val neutralHeadline: String,
    val summary: String? = null,
    val facts: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val claims: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val opinions: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val framing: List<kotlinx.serialization.json.JsonElement> = emptyList(),
    val missingContext: String? = null,
    val thinking: String? = null,
    val thinkingDe: String? = null,
    val verification: Verification? = null,
    val citedStudies: CitedStudies? = null,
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
    val isSaved: Boolean = false,
    val articles: List<ArticleOut>,
    val analysis: Analysis? = null,
    val analysisBasis: AnalysisBasis? = null,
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
    val secondaryBubbleId: Int? = null,
    val paywall: String,
    val subscriptionEnabled: Boolean,
    val active: Boolean,
    val healthStatus: String? = null,
    val lastError: String? = null,
    @SerialName("article_count_24h") val articleCount24h: Int = 0,
    val kind: String = "rss",
    val transcribe: Boolean = false,
    val suggested: Boolean = false,
    val loginAt: String? = null,
    val loginStatus: String? = null,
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
    val storyMaxArticles: Int = 0,
    val verifyEnabled: Boolean? = null,  // ohne Default-Wert, damit true und false immer gesendet werden
    val autoEnabled: Boolean = true,
    val autoFromHour: Int = 6,
    val autoToHour: Int = 23,
    val autoIntervalMin: Int = 60,
    val autoPerRun: Int = 3,
    val autoMinBubbles: Int = 2,
    val autoReanalyze: Boolean = true,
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
data class AutoStatus(
    val doneToday: Int,
    val perDay: Int,
    val runsLeftToday: Int,
    val nextRunAt: String? = null,
    val lastRunAt: String? = null,
    val candidates: Int,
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
    val totalDayEur: Double = 0.0,
    val totalMonthEur: Double = 0.0,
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
    val articlesTotal: Int? = null,
    val maxArticles: Int? = null,
    val defaultMaxArticles: Int? = null,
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
    val verification: Verification? = null,
    val articles: List<TopicArticle> = emptyList(),
    val freshness: TopicFreshness? = null,
    val thinking: String? = null,
    val thinkingDe: String? = null,
)

@Serializable
data class TranslateResult(val thinkingDe: String, val costEur: Double = 0.0)

@Serializable
data class TopicCreated(val id: Long, val status: String, val estCostEur: Double)


// ---------- Bibliothek ----------
@Serializable
data class Favorite(
    val id: Long,
    val query: String,
    val label: String? = null,
    val days: Int,
    val createdAt: String,
    @kotlinx.serialization.SerialName("new_stories_24h") val newStories24h: Int = 0,
    val autoStories: Boolean = false,
    val storyModel: String? = null,
    val storyEffort: String? = null,
    val storyMinSources: Int = 3,
    val storyPerDay: Int = 5,
    val autoReport: Boolean = false,
    val reportEveryH: Int = 24,
    val reportHour: Int = 7,
    val reportDepth: String = "standard",
    val reportModel: String? = null,
    val storiesToday: Int = 0,
    val nextReportAt: String? = null,
    val lastReportId: Long? = null,
    val lastReportStatus: String? = null,
)

/** Vollständige Themen-Einstellungen (alle Felder werden gesendet; "" = Standard aus den Einstellungen). */
@Serializable
data class FavoriteUpdate(
    val query: String,
    val label: String,
    val days: Int,
    val autoStories: Boolean,
    val storyModel: String,
    val storyEffort: String,
    val storyMinSources: Int,
    val storyPerDay: Int,
    val autoReport: Boolean,
    val reportEveryH: Int,
    val reportHour: Int,
    val reportDepth: String,
    val reportModel: String,
)

@Serializable
data class FavoriteIn(val query: String, val label: String? = null, val days: Int = 7)

@Serializable
data class AnalysisItem(
    val kind: String,
    val id: Long,
    val refId: Long,
    val title: String? = null,
    val subtitle: String? = null,
    val model: String,
    val costEur: Double? = null,
    val durationMs: Int? = null,
    val createdAt: String,
    val status: String,
    val version: Int? = null,
    val trigger: String = "manual",
    val newArticles: Int = 0,
    val superseded: Boolean = false,
)

@Serializable
data class AnalysisPage(val items: List<AnalysisItem>, val nextBefore: String? = null)

@Serializable
data class UsageItem(
    val id: Long,
    val ts: String,
    val purpose: String,
    val purposeLabel: String,
    val refId: Long? = null,
    val refLabel: String? = null,
    val model: String,
    val servedModel: String? = null,
    val status: String,
    val tokensIn: Int,
    val tokensOut: Int,
    val costEur: Double,
    val costUsd: Double,
    val durationMs: Int? = null,
    val detail: String? = null,
)

@Serializable
data class UsageTotals(val calls: Int, val costEur: Double, val costUsd: Double, val tokensIn: Long, val tokensOut: Long)

@Serializable
data class UsageHistory(val totals: UsageTotals, val items: List<UsageItem>, val nextBeforeId: Long? = null)


// ---------- Live-Fortschritt ----------
@Serializable
data class ProgressCount(val label: String, val count: Int)

@Serializable
data class LlmProgress(
    val model: String,
    val phase: String,
    val status: String? = null,
    val section: String? = null,
    val sectionLabel: String? = null,
    val counts: List<ProgressCount> = emptyList(),
    val headline: String? = null,
    val thinking: String = "",
    val outputChars: Int = 0,
    val elapsedMs: Long = 0,
    val expectedMs: Long? = null,
    val startedAt: String,
    val finishedAt: String? = null,
)

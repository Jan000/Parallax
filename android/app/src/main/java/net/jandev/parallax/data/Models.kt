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

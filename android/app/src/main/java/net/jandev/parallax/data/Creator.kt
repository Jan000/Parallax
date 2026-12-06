package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Creator-Modus (Server: app/creator/generate.py, app/api/creator.py). */
@Serializable
data class CreatorIn(val kind: String, val refId: Long, val seconds: Int, val tone: String, val ownScript: String?, val model: String?, val overrideBudget: Boolean)

@Serializable
data class CreatorPreview(val title: String = "", val sources: Int = 0, val defaultModel: String = "", val quotes: List<Quote> = emptyList(), val apiKeyConfigured: Boolean = true)

@Serializable
data class CreatorCard(val text: String, val status: String, val by: String = "", val refs: List<String> = emptyList())

@Serializable
data class CreatorIssue(val quote: String, val problem: String, val suggestion: String)

@Serializable
data class CreatorResult(
    val title: String = "",
    val hook: String = "",
    val script: String = "",
    val scriptWithSources: String = "",
    val cards: List<CreatorCard> = emptyList(),
    val caveat: String = "",
    val hashtags: List<String> = emptyList(),
    val neutrality: List<CreatorIssue> = emptyList(),
    val description: String = "",
    val words: Int = 0,
    val secondsEst: Int = 0,
)

@Serializable
data class CreatorOut(val id: Long, val kind: String, val refId: Long, val result: CreatorResult? = null, val model: String? = null, val costEur: Double = 0.0, val createdAt: String? = null)

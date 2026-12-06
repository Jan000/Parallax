package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Belegprüfung einer Analyse (Server: app/verify/evidence.py). */
@Serializable
data class Verification(
    val checkedAt: String? = null,
    val model: String? = null,
    val costEur: Double = 0.0,
    val status: String? = null,
    val summary: Map<String, Int> = emptyMap(),
    val items: Map<String, List<EvidenceCheck>> = emptyMap(),
    val wording: List<List<Boolean>> = emptyList(),
)

@Serializable
data class EvidenceCheck(
    val verdict: String,
    val quote: String? = null,
    val articleId: Long? = null,
    val note: String? = null,
    val claimed: String? = null,
    val claimedQuote: String? = null,
    val quoteSimilarity: Double? = null,
)


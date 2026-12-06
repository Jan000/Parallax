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


/** Zitierte Studien/Berichte einer Story-Analyse (Server: app/research/cited.py). */
@Serializable
data class CitedStudies(val checkedAt: String? = null, val items: List<CitedItem> = emptyList())

@Serializable
data class CitedItem(
    val kind: String,
    val by: String = "",
    val topic: String = "",
    val finding: String = "",
    val year: Int? = null,
    val mentions: List<CitedMention> = emptyList(),
    val study: CitedStudy? = null,
)

@Serializable
data class CitedMention(val articleId: Long? = null, val source: String = "", val quote: String = "")

@Serializable
data class CitedStudy(
    val id: String? = null,
    val dbId: Long? = null,
    val title: String? = null,
    val year: Int? = null,
    val url: String? = null,
    val venue: String? = null,
    val type: String? = null,
    val evidence: StudyEvidence? = null,
)

/** Qualität der Analysen laut Belegprüfung (GET /verify/stats). */
@Serializable
data class VerifyBucket(
    val analyses: Int = 0, val checked: Int = 0, val belegt: Int = 0, val teilweise: Int = 0,
    @kotlinx.serialization.SerialName("nicht_belegt") val nichtBelegt: Int = 0,
    val widerspricht: Int = 0, @kotlinx.serialization.SerialName("zitat_fehlt") val zitatFehlt: Int = 0,
    val rate: Double? = null, val model: String? = null, val week: String? = null,
)

@Serializable
data class VerifyStats(
    val days: Int = 90, val analyses: Int = 0, val checked: Int = 0, val belegt: Int = 0, val teilweise: Int = 0,
    @kotlinx.serialization.SerialName("nicht_belegt") val nichtBelegt: Int = 0,
    val widerspricht: Int = 0, @kotlinx.serialization.SerialName("zitat_fehlt") val zitatFehlt: Int = 0,
    val rate: Double? = null,
    val byModel: List<VerifyBucket> = emptyList(),
    val bySection: Map<String, VerifyBucket> = emptyMap(),
    val byWeek: List<VerifyBucket> = emptyList(),
)

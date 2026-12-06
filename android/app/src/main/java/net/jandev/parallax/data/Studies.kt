package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Studien-Archiv: alle je vom Recherche-Assistenten gefundenen/gelesenen Studien. */
@Serializable
data class StudyCard(
    val id: String? = null,
    val dbId: Long,
    val title: String? = null,
    val year: Int? = null,
    val type: String? = null,
    val venue: String? = null,
    val authors: List<String>? = null,
    val url: String? = null,
    val retracted: Boolean = false,
    val hasFulltext: Boolean = false,
    val fulltextSource: String? = null,
    val fulltextChars: Int = 0,
    val hasFile: Boolean = false,
    val useCount: Int = 0,
    val lastUsedAt: String? = null,
)

@Serializable
data class StudyPage(val total: Int = 0, val withFulltext: Int = 0, val studies: List<StudyCard> = emptyList())

@Serializable
data class StudyEvidence(val level: Int? = null, val designs: List<String> = emptyList(), val strength: String? = null, val peerReview: String? = null)

@Serializable
data class StudyMeta(
    val evidence: StudyEvidence? = null,
    val publisher: String? = null,
    val institutions: List<String>? = null,
    val language: String? = null,
    val studyDesign: List<String>? = null,
    val topic: String? = null,
    val citedBy: Int? = null,
    val citationPercentile: Int? = null,
    val funders: List<String>? = null,
    val peerReviewedVenue: Boolean? = null,
    val warning: String? = null,
    val oaUrl: String? = null,
)

@Serializable
data class StudyDetail(
    val dbId: Long,
    val id: String? = null,
    val title: String? = null,
    val year: Int? = null,
    val type: String? = null,
    val venue: String? = null,
    val authors: List<String>? = null,
    val url: String? = null,
    val retracted: Boolean = false,
    val hasFile: Boolean = false,
    val fulltextSource: String? = null,
    val useCount: Int = 0,
    val meta: StudyMeta = StudyMeta(),
    val abstract: String? = null,
    val fulltext: String? = null,
    val fulltextUrl: String? = null,
    val fulltextStatus: String? = null,
    val firstSeenAt: String? = null,
)

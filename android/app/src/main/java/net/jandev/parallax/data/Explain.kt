package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Erklärstufen (Server: app/creator/explain.py). */
@Serializable
data class ExplainIn(val kind: String, val refId: Long, val level: String, val force: Boolean)

@Serializable
data class ExplainTerm(val term: String, val explanation: String)

@Serializable
data class ExplainEvent(val date: String, val text: String)

@Serializable
data class ExplainOut(
    val level: String = "",
    val explanation: String = "",
    val whyItMatters: String = "",
    val background: List<ExplainEvent> = emptyList(),
    val glossary: List<ExplainTerm> = emptyList(),
    val mediaLiteracy: String = "",
    val questions: List<String> = emptyList(),
    val outline: List<String> = emptyList(),
    val costEur: Double = 0.0,
    val cached: Boolean = false,
)

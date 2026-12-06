package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Akteursprofil (Server: app/research/actors.py). */
@Serializable
data class ActorProfile(
    val name: String,
    val days: Int = 30,
    val mentions: Int = 0,
    val byBubble: Map<String, Int> = emptyMap(),
    val statements: List<ActorStatement> = emptyList(),
    val stories: List<ActorStory> = emptyList(),
    val related: List<String> = emptyList(),
    val note: String? = null,
    val politician: ActorPolitician? = null,
    val wikipedia: ActorWiki? = null,
)

@Serializable
data class ActorStatement(
    val text: String,
    val kind: String = "direkt",
    val topic: String? = null,
    val source: String = "",
    val bubble: String? = null,
    val date: String? = null,
    val url: String? = null,
)

@Serializable
data class ActorStory(val id: Long, val title: String? = null, val lastUpdated: String? = null, val sources: Int = 0)

@Serializable
data class ActorMandate(val label: String? = null, val fraction: String? = null)

@Serializable
data class ActorSidejob(val label: String? = null, val organization: String? = null, val incomeLevel: String? = null)

@Serializable
data class ActorPolitician(
    val name: String? = null,
    val party: String? = null,
    val born: Int? = null,
    val occupation: String? = null,
    val url: String? = null,
    val mandates: List<ActorMandate> = emptyList(),
    val sidejobs: List<ActorSidejob> = emptyList(),
)

@Serializable
data class ActorWiki(val title: String? = null, val url: String? = null, val text: String? = null)

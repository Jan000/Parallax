package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Recherche-Projekte (Server: app/api/projects.py). Request-Modelle ohne Default-Werte (encodeDefaults = false). */
@Serializable
data class ProjectSummary(val id: Long, val name: String, val description: String? = null, val items: Int = 0, val updatedAt: String? = null)

@Serializable
data class ProjectItemOut(
    val id: Long,
    val kind: String,
    val refId: Long? = null,
    val refText: String? = null,
    val title: String? = null,
    val note: String? = null,
    val createdAt: String? = null,
)

@Serializable
data class ProjectDetail(val id: Long, val name: String, val description: String? = null, val updatedAt: String? = null, val items: List<ProjectItemOut> = emptyList())

@Serializable
data class ProjectIn(val name: String, val description: String?)

@Serializable
data class ProjectItemIn(val kind: String, val refId: Long?, val refText: String?, val title: String?, val note: String?)

@Serializable
data class ProjectNoteIn(val note: String?, val title: String?)

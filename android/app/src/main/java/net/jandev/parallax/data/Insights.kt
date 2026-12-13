package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Einblicke (Server: app/insights/attention.py): Aufmerksamkeit je Bubble als Heatmap. */
@Serializable
data class InsightBubble(val id: Int, val slug: String, val name: String, val color: String)

@Serializable
data class InsightCell(val n: Int = 0, val share: Double = 0.0, val index: Double = 1.0)

@Serializable
data class InsightRow(
    val id: Long? = null,
    val label: String,
    val category: String? = null,
    val total: Int = 0,
    /** Schlüssel = Bubble-ID als Text. */
    val cells: Map<String, InsightCell> = emptyMap(),
)

@Serializable
data class AttentionMap(
    val days: Int,
    val kind: String,
    val bubbles: List<InsightBubble> = emptyList(),
    val bubbleTotals: Map<String, Int> = emptyMap(),
    val rows: List<InsightRow> = emptyList(),
    val categories: List<String> = emptyList(),
    val note: String? = null,
)

/** Akteursseite: Sichtbarkeit je Bubble (relativ) und Netzwerk der Ko-Nennungen. */
@Serializable
data class ActorInsights(
    val name: String,
    val days: Int,
    val mentions: Int = 0,
    val visibility: List<ActorVisibility> = emptyList(),
    val network: ActorNetwork = ActorNetwork(),
)

@Serializable
data class ActorVisibility(
    val bubbleId: Int,
    val name: String,
    val color: String,
    val n: Int = 0,
    val total: Int = 0,
    @kotlinx.serialization.SerialName("per_1000") val per1000: Double = 0.0,
    val index: Double? = null,
)

@Serializable
data class ActorNetwork(
    val center: String = "",
    val articles: Int = 0,
    val nodes: List<NetworkNode> = emptyList(),
    val edges: List<NetworkEdge> = emptyList(),
    /** "sentence" = Verbindung bei Nennung im selben Satz, "article" = im selben Artikel. */
    val unit: String = "article",
    val units: Int = 0,
    val groups: Int = 0,
)

/** Knoten mit Rang (1 = am häufigsten mitgenannt) und Layout-Position in [-1, 1] (Server: Kräfte-Layout). */
@Serializable
data class NetworkNode(
    val name: String,
    val count: Int,
    val rank: Int = 0,
    val person: Boolean = false,
    /** person | party | organization | place | event | other (Register: spaCy bzw. KI) */
    val kind: String? = null,
    /** automatisch erkannte Gruppe (0 = größte), -1 = keine */
    val community: Int = -1,
    val x: Double = 0.0,
    val y: Double = 0.0,
)

/** Kante: [weight] = gemeinsame Artikel, [strength] = Stärke 0–1 (gemeinsam / √(A·B); zur Mitte: Anteil der Artikel). */
@Serializable
data class NetworkEdge(val a: String, val b: String, val weight: Int, val strength: Double = 0.0, val lift: Double = 0.0, val z: Double = 0.0)


/** KI-Beschreibung des Netzwerks (Server: app/insights/relations.py). status: none | running | ok | empty | error | blocked … */
@Serializable
data class ActorRelations(
    val status: String = "none",
    val detail: String? = null,
    val stale: Boolean = false,
    val quoteEur: Double? = null,
    val pairs: Int? = null,
    val model: String? = null,
    val createdAt: String? = null,
    val costEur: Double? = null,
    val articles: Int? = null,
    val units: Int? = null,
    val summary: String? = null,
    /** Gruppen-ID (als Text) → Kurzname */
    val groups: Map<String, String> = emptyMap(),
    val relations: List<Relation> = emptyList(),
    /** Stufen mit Kostenangebot für die noch fehlenden Paare */
    val levels: List<RelationLevel> = emptyList(),
    val levelsDone: List<String> = emptyList(),
    val totalPairs: Int? = null,
    val progress: String? = null,
    val partial: Boolean = false,
)

@Serializable
data class RelationLevel(val key: String, val pairs: Int, val new: Int, val quoteEur: Double)

@Serializable
data class Relation(
    val a: String,
    val b: String,
    val label: String,
    val description: String = "",
    val articleIds: List<Long> = emptyList(),
    val evidence: List<RelationEvidence> = emptyList(),
    val check: EvidenceCheck? = null,
)

@Serializable
data class RelationEvidence(val articleId: Long, val title: String = "", val url: String = "", val source: String = "")

@Serializable
data class InsightsAiSettings(
    val enabled: Boolean = true,
    val lastRunAt: String? = null,
    val lastStatus: String? = null,
    val namesAi: Int = 0,
    val namesTyped: Int = 0,
)

@Serializable
data class InsightsAiIn(val enabled: Boolean)

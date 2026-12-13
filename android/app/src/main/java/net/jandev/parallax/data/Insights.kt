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
)

/** Knoten mit Rang (1 = am häufigsten mitgenannt) und Layout-Position in [-1, 1] (Server: Kräfte-Layout). */
@Serializable
data class NetworkNode(
    val name: String,
    val count: Int,
    val rank: Int = 0,
    val person: Boolean = false,
    val x: Double = 0.0,
    val y: Double = 0.0,
)

/** Kante: [weight] = gemeinsame Artikel, [strength] = Stärke 0–1 (gemeinsam / √(A·B); zur Mitte: Anteil der Artikel). */
@Serializable
data class NetworkEdge(val a: String, val b: String, val weight: Int, val strength: Double = 0.0, val lift: Double = 0.0, val z: Double = 0.0)

package net.jandev.parallax.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

/** Recherche-Assistent: Gespräche, Nachrichten, vorgeschlagene Aktionen (mit Bestätigung). */

@Serializable
data class ChatSession(
    val id: Long,
    val title: String? = null,
    val model: String,
    val context: JsonObject? = null,
    val costEur: Double = 0.0,
    val status: String = "idle",
    val createdAt: String? = null,
    val updatedAt: String? = null,
)

@Serializable
data class ChatSessionIn(val model: String, val context: Map<String, String>)

@Serializable
data class ChatToolChip(val label: String, val status: String)

@Serializable
data class ActionQuote(val defaultModel: String = "", val quotes: List<Quote> = emptyList(), val articles: Int? = null)

@Serializable
data class ChatAction(
    val id: Long,
    val tool: String,
    val summary: String,
    val quote: ActionQuote? = null,
    val status: String,
)

@Serializable
data class ChatAttachment(val type: String = "pdf", val title: String, val path: String)

@Serializable
data class ChatItem(
    val id: Long,
    val role: String,
    val text: String = "",
    val tools: List<ChatToolChip> = emptyList(),
    val actions: List<ChatAction> = emptyList(),
    val attachments: List<ChatAttachment> = emptyList(),
    val costEur: Double = 0.0,
    val createdAt: String? = null,
    val verification: ChatVerification? = null,
)

/** Belegprüfung einer Antwort im Modus „Behauptung prüfen“ (Server: app/verify/claims.py). */
@Serializable
data class ChatVerification(
    val status: String? = null,
    val checked: Int = 0,
    val belegt: Int = 0,
    val problems: List<ChatVerificationProblem> = emptyList(),
    val costEur: Double = 0.0,
)

@Serializable
data class ChatVerificationProblem(val statement: String = "", val verdict: String? = null, val note: String? = null)

@Serializable
data class ChatDetail(
    val id: Long,
    val title: String? = null,
    val model: String,
    val depth: String = "",
    val costEur: Double = 0.0,
    val status: String = "idle",
    val items: List<ChatItem> = emptyList(),
)

@Serializable
data class ChatAsk(val text: String, val depth: String)

@Serializable
data class ChatDecision(val decision: String, val model: String, val overrideBudget: Boolean)

@Serializable
data class ChatSettings(
    val enabled: Boolean,
    val model: String,
    val effort: String,
    val dailyBudgetEur: Double,
    val maxRounds: Int,
    val webSearch: Boolean = true,
    val webSearchMax: Int = 5,
    val depth: String = "gruendlich",
    val spentTodayEur: Double = 0.0,
)

/** Recherchetiefe (Server: app/chat/agent.DEPTHS). */
val CHAT_DEPTHS = listOf("schnell" to "Schnell", "gruendlich" to "Gründlich", "tief" to "Tief")

@Serializable
data class ChatSettingsUpdate(val enabled: Boolean, val model: String, val effort: String, val dailyBudgetEur: Double, val maxRounds: Int, val webSearch: Boolean, val webSearchMax: Int, val depth: String)

// Einzelne SSE-Ereignisse
@Serializable
data class ChatDelta(val delta: String = "")

@Serializable
data class ChatToolEvent(val name: String, val label: String, val status: String)

@Serializable
data class ChatDone(val costEur: Double = 0.0, val sessionCostEur: Double = 0.0)

@Serializable
data class ChatError(val message: String, val code: String? = null)

@Serializable
data class ChatContinue(val overrideBudget: Boolean)

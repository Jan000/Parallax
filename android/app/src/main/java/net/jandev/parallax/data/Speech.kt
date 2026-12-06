package net.jandev.parallax.data

import kotlinx.serialization.Serializable

/** Sprechtext vom Server: Abschnitte mit einzelnen Sätzen (für Hervorhebung und Fortsetzen). */
@Serializable
data class SpeechSection(val heading: String? = null, val sentences: List<String> = emptyList(), val storyIds: List<Long> = emptyList())

@Serializable
data class SpeechDoc(
    val title: String,
    val kind: String,
    val refId: Long? = null,
    val sections: List<SpeechSection> = emptyList(),
    val sentenceCount: Int = 0,
    val minutes: Double = 0.0,
)

@Serializable
data class SpeechTextIn(val title: String, val text: String)

// ---------- Audio-Briefings ----------
@Serializable
data class BriefingSummary(
    val id: Long,
    val title: String? = null,
    val status: String,
    val trigger: String = "auto",
    val periodStart: String,
    val periodEnd: String,
    val minutes: Int = 5,
    val model: String? = null,
    val costEur: Double = 0.0,
    val error: String? = null,
    val heard: Boolean = false,
    val sections: Int = 0,
    val createdAt: String,
)

@Serializable
data class BriefingSection(val heading: String, val text: String, val storyIds: List<Long> = emptyList())

@Serializable
data class StoryRef(val id: Long, val title: String)

@Serializable
data class BriefingDetail(
    val id: Long,
    val title: String? = null,
    val status: String,
    val periodStart: String,
    val periodEnd: String,
    val model: String? = null,
    val costEur: Double = 0.0,
    val error: String? = null,
    val heard: Boolean = false,
    val createdAt: String,
    val sections: List<BriefingSection> = emptyList(),
    val stories: List<StoryRef> = emptyList(),
    val speech: SpeechDoc,
)

@Serializable
data class BriefingPeriod(val hours: Int, val minutes: Int)

@Serializable
data class BriefingCreate(val hours: Int, val minutes: Int, val model: String, val overrideBudget: Boolean)

@Serializable
data class BriefingPreview(
    val stories: Int,
    val dossiers: Int,
    val minutes: Int,
    val defaultModel: String,
    val quotes: List<Quote> = emptyList(),
    val budgetRemainingEur: Double = 0.0,
    val apiKeyConfigured: Boolean = true,
)

@Serializable
data class BriefingSettings(
    val enabled: Boolean,
    val times: List<String>,
    val intervalH: Int,
    val fromHour: Int,
    val toHour: Int,
    val minutes: Int,
    val categories: List<String>,
    val dossiers: Boolean,
    val favorites: Boolean,
    val model: String,
    val dailyBudgetEur: Double,
)

@Serializable
data class BriefingStatus(
    val lastRunAt: String? = null,
    val lastStatus: String? = null,
    val nextRunAt: String? = null,
    val spentTodayEur: Double = 0.0,
    val costPerBriefingEur: Double? = null,
    val runsPerDay: Int = 0,
    val unheard: Int = 0,
)

@Serializable
data class BriefingConfig(val settings: BriefingSettings, val status: BriefingStatus)

package net.jandev.parallax.data

import kotlinx.serialization.Serializable

@Serializable
data class GroupCard(
    val id: Long,
    val label: String,
    val category: String,
    val storyCount: Int,
    val recentCount: Int = 0,
    val sourceCount: Int,
    val relevance: Double = 0.0,
    val lastUpdated: String? = null,
    val coverage: List<Coverage> = emptyList(),
    val stories: List<StoryCard> = emptyList(),
)

@Serializable
data class OverviewSection(
    val title: String,
    val groups: List<GroupCard> = emptyList(),
    val singles: List<StoryCard> = emptyList(),
    val singlesTotal: Int = 0,
)

@Serializable
data class Overview(
    val topStories: List<StoryCard> = emptyList(),
    val sections: List<OverviewSection> = emptyList(),
    val ungrouped: List<StoryCard> = emptyList(),
    val groupingEnabled: Boolean = true,
    val lastRunAt: String? = null,
)

@Serializable
data class GroupDetail(
    val id: Long,
    val label: String,
    val category: String,
    val storyCount: Int = 0,
    val sourceCount: Int = 0,
    val lastUpdated: String? = null,
    val stories: List<StoryCard> = emptyList(),
)

/** Alle Felder ohne Default (encodeDefaults=false). */
@Serializable
data class GroupingSettings(
    val enabled: Boolean,
    val model: String,
    val fromHour: Int,
    val toHour: Int,
    val intervalMin: Int,
    val maxStories: Int,
    val minSources: Int,
    val dailyBudgetEur: Double,
    val merge: Boolean,
    val mergeThreshold: Double,
)

@Serializable
data class GroupingStatus(
    val lastRunAt: String? = null,
    val lastStatus: String? = null,
    val nextRunAt: String? = null,
    val spentTodayEur: Double = 0.0,
    val costPerRunEur: Double? = null,
    val runsPerDay: Int = 0,
    val projectedMonthEur: Double? = null,
    val pendingStories: Int = 0,
    val activeGroups: Int = 0,
)

@Serializable
data class GroupingConfig(
    val enabled: Boolean,
    val model: String,
    val fromHour: Int,
    val toHour: Int,
    val intervalMin: Int,
    val maxStories: Int,
    val minSources: Int,
    val dailyBudgetEur: Double,
    val merge: Boolean,
    val mergeThreshold: Double,
    val status: GroupingStatus = GroupingStatus(),
) {
    fun settings() = GroupingSettings(enabled, model, fromHour, toHour, intervalMin, maxStories, minSources, dailyBudgetEur, merge, mergeThreshold)
}

/** KI-Feinzuordnung kleiner Storys (Backend: cluster/judge.py). Alle Felder ohne Default (encodeDefaults=false). */
@Serializable
data class ClusterJudgeSettings(val enabled: Boolean, val model: String, val dailyBudgetEur: Double)

@Serializable
data class ClusterJudgeStatus(
    val lastRunAt: String? = null,
    val lastStatus: String? = null,
    val spentTodayEur: Double = 0.0,
    val checkedToday: Int = 0,
    val mergedToday: Int = 0,
    val projectedMonthEur: Double? = null,
)

@Serializable
data class ClusterJudgeConfig(
    val enabled: Boolean,
    val model: String,
    val dailyBudgetEur: Double,
    val status: ClusterJudgeStatus = ClusterJudgeStatus(),
)

@Serializable
data class IndexItem(val id: Long, val label: String, val storyCount: Int, val recentCount: Int = 0, val lastUpdated: String? = null)

@Serializable
data class IndexSection(val title: String, val topics: List<IndexItem> = emptyList())

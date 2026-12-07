package net.jandev.parallax.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** Systemstatus, Backups, Datenaufbewahrung, Benachrichtigungen. */
@Serializable
data class QueueState(val queue: String, val todo: Int = 0, val doing: Int = 0, val failed: Int = 0)

@Serializable
data class FailedTask(val task: String, val at: String? = null, val n: Int = 0)

@Serializable
data class SourceProblem(val name: String, val status: String? = null, val error: String? = null, val errors: Int? = null)

@Serializable
data class FulltextBubble(val bubble: String, val articles: Int = 0, val percent: Int = 0)

@Serializable
data class FulltextProblem(val name: String, val articles: Int = 0, val percent: Int = 0, val reason: String? = null)

@Serializable
data class BackupLast(val at: String? = null, val file: String? = null, val bytes: Long = 0, val status: String? = null, val seconds: Int = 0, val error: String? = null)

@Serializable
data class BackupFile(val name: String, val bytes: Long)

@Serializable
data class BackupInfo(
    val available: Boolean = false,
    val last: BackupLast? = null,
    val pending: Boolean = false,
    val count: Int = 0,
    val bytes: Long = 0,
    val files: List<BackupFile> = emptyList(),
)

@Serializable
data class DiskInfo(val total: Long = 0, val free: Long = 0)

@Serializable
data class SystemSettings(
    val backupHour: Int,
    val backupKeepDays: Int,
    val fulltextDays: Int,
    val briefingsDays: Int,
    val jobsDays: Int,
)

@Serializable
data class RetentionInfo(val lastRunAt: String? = null, val lastStatus: String? = null)

@Serializable
data class SystemStatus(
    val databaseBytes: Long = 0,
    val counts: Map<String, Long> = emptyMap(),
    val lastArticleAt: String? = null,
    val queues: List<QueueState> = emptyList(),
    @SerialName("failed_24h") val failed24h: List<FailedTask> = emptyList(),
    val sourceProblems: List<SourceProblem> = emptyList(),
    val fulltextByBubble: List<FulltextBubble> = emptyList(),
    val fulltextProblems: List<FulltextProblem> = emptyList(),
    val mediaBytes: Map<String, Long> = emptyMap(),
    val disk: DiskInfo = DiskInfo(),
    val backup: BackupInfo = BackupInfo(),
    val settings: SystemSettings,
    val retention: RetentionInfo = RetentionInfo(),
)

@Serializable
data class RetentionResult(val fulltexts: Int = 0, val briefings: Int = 0, val jobs: Int = 0)

@Serializable
data class NotificationItem(val type: String, val id: Long, val title: String, val text: String = "", val at: String)

@Serializable
data class Notifications(val now: String, val items: List<NotificationItem> = emptyList())

@Serializable
data class NotifyIn(val notify: Boolean)

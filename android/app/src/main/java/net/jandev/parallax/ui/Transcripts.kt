package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import net.jandev.parallax.data.DoneTranscript
import net.jandev.parallax.data.QueuedTranscript
import net.jandev.parallax.data.TranscriptQueue
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private val HM = DateTimeFormatter.ofPattern("HH:mm", Locale.GERMAN)
private val DHM = DateTimeFormatter.ofPattern("dd.MM. HH:mm", Locale.GERMAN)

/** Uhrzeit (heute) bzw. Datum + Uhrzeit in lokaler Zeit. */
private fun clock(iso: String?): String {
    val t = iso?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() } ?: return "–"
    val z = t.atZoneSameInstant(ZoneId.systemDefault())
    return if (z.toLocalDate() == LocalDate.now()) z.format(HM) else z.format(DHM)
}

private fun kindName(k: String) = when (k) {
    "youtube" -> "YouTube"
    "mediathek" -> "Mediathek"
    "podcast" -> "Podcast"
    else -> "Web"
}

private fun secs(s: Double): String =
    if (s < 90) "${"%.0f".format(Locale.GERMAN, s)} s" else "${"%.1f".format(Locale.GERMAN, s / 60)} Min."

private fun runSummary(r: Map<String, Int>): String {
    val parts = listOfNotNull(
        r["subtitles"]?.takeIf { it > 0 }?.let { "$it Untertitel" },
        r["whisper"]?.takeIf { it > 0 }?.let { "$it Whisper" },
        r["skipped"]?.takeIf { it > 0 }?.let { "$it ohne Transkript" },
        r["failed"]?.takeIf { it > 0 }?.let { "$it Fehler" },
    )
    return parts.joinToString(" · ").ifEmpty { "nichts erledigt" }
}

/** Transkript-Warteschlange: was wartet, warum, wann ungefähr – und was zuletzt fertig wurde. */
@Composable
fun TranscriptQueueScreen(vm: AppViewModel, onBack: () -> Unit) {
    var data by remember { mutableStateOf<Result<TranscriptQueue>?>(null) }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var show by remember { mutableStateOf<Long?>(null) }
    val scope = rememberCoroutineScope()
    fun reload() = scope.launch { data = vm.transcriptQueue() }
    LaunchedEffect(Unit) {
        while (true) { data = vm.transcriptQueue(); delay(60_000) }
    }
    show?.let { TranscriptDialog(vm, it) { show = null } }
    Scaffold(topBar = {
        SimpleTopBar("Transkripte", onBack) { IconButton(onClick = { reload() }) { Icon(Icons.Default.Refresh, "Aktualisieren") } }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            val r = data
            when {
                r == null -> CircularProgressIndicator(Modifier.padding(24.dp))
                r.isFailure -> Text(r.exceptionOrNull()?.message ?: "Fehler", color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(16.dp))
                else -> {
                    val q = r.getOrThrow()
                    QueueSummary(q)
                    PrimaryTabRow(selectedTabIndex = tab) {
                        Tab(tab == 0, { tab = 0 }, text = { Text("Wartend (${q.pending.size})", maxLines = 1) })
                        Tab(tab == 1, { tab = 1 }, text = { Text("Fertig 24 h (${q.recent.size})", maxLines = 1) })
                    }
                    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp, 8.dp)) {
                        if (tab == 0) {
                            if (q.pending.isEmpty()) item { Text("Nichts in der Warteschlange.", style = MaterialTheme.typography.bodyMedium) }
                            items(q.pending, key = { it.id }) { PendingRow(it) }
                        } else {
                            if (q.recent.isEmpty()) item { Text("In den letzten 24 Stunden wurde nichts transkribiert.", style = MaterialTheme.typography.bodyMedium) }
                            items(q.recent, key = { it.id }) { DoneRow(it) { show = it.id } }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun QueueSummary(q: TranscriptQueue) {
    val small = MaterialTheme.typography.bodySmall
    Column(Modifier.padding(16.dp, 4.dp, 16.dp, 12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text("Nächster Lauf ${clock(q.nextRunAt)} · alle ${q.runEveryMin} Min.", style = MaterialTheme.typography.bodyMedium)
        q.lastRun?.let { run ->
            Text("Letzter Lauf ${clock(run.startedAt)}: ${runSummary(run.result)}", style = small)
        }
        q.youtubeBlocked?.let { Text("YouTube: $it", style = small, color = MaterialTheme.colorScheme.error) }
            ?: Text(
                (if (q.lastRun?.youtubeThrottled == true) "YouTube hat zuletzt gebremst (zu viele Anfragen). " else "") +
                    "Zurzeit ca. ${"%.1f".format(Locale.GERMAN, q.youtubePerRun)} YouTube-Videos je Lauf.",
                style = small,
            )
        q.whisperLeftMin?.let { Text(if (q.whisperUnlimited) "Whisper ohne Tageslimit" else "Whisper heute noch ${it.toInt()} Min. Audio frei", style = small) }
        if (q.timing.isNotEmpty()) {
            Text("Bearbeitungszeit (7 Tage)", style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 6.dp))
            q.timing.forEach { t ->
                val way = if (t.source == "whisper") "Whisper" else "Untertitel"
                val perMin = t.sPerMediaMin?.let { " · ${"%.1f".format(Locale.GERMAN, it)} s je Minute" } ?: ""
                Text("${kindName(t.kind)}, $way: ${t.count}× · Ø ${secs(t.avgS)} je Beitrag$perMin", style = small)
            }
        }
        Text(
            "Neueste Beiträge zuerst; was älter als 3 Tage ist, wird nicht mehr nachgeholt. Zeiten sind Schätzungen.",
            style = small, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun PendingRow(p: QueuedTranscript) {
    Column(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
        Text(p.title, style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Text(
            listOfNotNull(p.sourceName, kindName(p.kind).takeUnless { p.sourceName.contains(it, ignoreCase = true) }, durationText(p.durationS)).joinToString(" · "),
            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        val (line, warn) = when {
            p.etaAt == null -> p.reason to false
            p.expiresFirst -> "${p.reason} · kommt vermutlich nicht mehr dran (verfällt ${clock(p.expiresAt)})" to true
            else -> "${p.reason} · ca. ${clock(p.etaAt)}" to false
        }
        Text(line, style = MaterialTheme.typography.bodySmall, color = if (warn) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
    }
}

@Composable
private fun DoneRow(d: DoneTranscript, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 8.dp)) {
        Text(d.title, style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Text(
            listOfNotNull(d.sourceName, transcriptLabel(d.source), durationText(d.durationS), "fertig ${clock(d.transcribedAt)}").joinToString(" · "),
            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

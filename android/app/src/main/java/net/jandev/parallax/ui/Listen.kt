package net.jandev.parallax.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.audio.Tts
import net.jandev.parallax.data.BriefingPreview
import net.jandev.parallax.data.BriefingSettings
import net.jandev.parallax.data.BriefingSummary

private fun icon(name: String, path: String) = ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f)
    .addPath(addPathNodes(path), fill = SolidColor(androidx.compose.ui.graphics.Color.Black)).build()

val ListenIcon = icon("Headphones", "M12,1c-4.97,0 -9,4.03 -9,9v7c0,1.66 1.34,3 3,3h3v-8H5v-2c0,-3.87 3.13,-7 7,-7s7,3.13 7,7v2h-4v8h3c1.66,0 3,-1.34 3,-3v-7c0,-4.97 -4.03,-9 -9,-9z")
val PauseIcon = icon("Pause", "M6,19h4V5H6v14zM14,5v14h4V5h-4z")
val SkipNextIcon = icon("SkipNext", "M6,18l8.5,-6L6,6v12zM16,6v12h2V6h-2z")
val SkipPrevIcon = icon("SkipPrevious", "M6,6h2v12H6zM9.5,12l8.5,6V6z")
val Replay5Icon = icon("Back", "M11,18V6l-8.5,6 8.5,6zM11.5,12l8.5,6V6l-8.5,6z")
val Forward5Icon = icon("Fwd", "M4,18l8.5,-6L4,6v12zM13,6v12l8.5,-6L13,6z")

/** „Vorlesen“-Knopf für Top-Bars. */
@Composable
fun ListenButton(onClick: () -> Unit) {
    IconButton(onClick = onClick) { Icon(ListenIcon, "Vorlesen") }
}

// ---------------------------------------------------------------- Mini-Player (unten in der App)

@Composable
fun MiniPlayer(onOpen: () -> Unit) {
    val st by Tts.state.collectAsStateWithLifecycle()
    val doc = st.doc ?: return
    Surface(tonalElevation = 6.dp, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.navigationBarsPadding()) {
            LinearProgressIndicator(progress = { if (st.total > 0) (st.index + 1f) / st.total else 0f }, modifier = Modifier.fillMaxWidth())
            Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(start = 16.dp, end = 4.dp, top = 4.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(ListenIcon, null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f).padding(start = 12.dp)) {
                    Text(doc.title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
                    Text(doc.sections.getOrNull(st.sectionIndex)?.heading ?: "Satz ${st.index + 1} von ${st.total}", maxLines = 1,
                        overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                IconButton(onClick = Tts::toggle) { Icon(if (st.playing) PauseIcon else Icons.Filled.PlayArrow, if (st.playing) "Pause" else "Abspielen") }
                IconButton(onClick = Tts::close) { Icon(Icons.Filled.Close, "Beenden") }
            }
        }
    }
}

// ---------------------------------------------------------------- Player mit Transkript

private val RATES = listOf(0.9f, 1f, 1.2f, 1.4f, 1.6f)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PlayerScreen(vm: AppViewModel, onBack: () -> Unit, onOpenStory: (Long) -> Unit) {
    val st by Tts.state.collectAsStateWithLifecycle()
    val briefing by vm.briefing.collectAsStateWithLifecycle()
    val doc = st.doc
    val list = rememberLazyListState()
    var voiceMenu by remember { mutableStateOf(false) }
    // Zeilen: Überschriften + Sätze, für Hervorhebung und Auto-Scroll
    val rows = remember(doc) {
        val out = mutableListOf<Triple<Int, String, Boolean>>()  // (Satzindex oder Abschnitt, Text, istÜberschrift)
        var n = 0
        doc?.sections?.forEachIndexed { si, s ->
            if (!s.heading.isNullOrBlank()) out += Triple(si, s.heading, true)
            s.sentences.forEach { out += Triple(n++, it, false) }
        }
        out
    }
    LaunchedEffect(st.index, doc) {
        val r = rows.indexOfFirst { !it.third && it.first == st.index }
        if (r >= 0) list.animateScrollToItem((r - 2).coerceAtLeast(0))
    }
    Scaffold(topBar = { SimpleTopBar(doc?.title ?: "Vorlesen", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            if (doc == null) {
                Text("Nichts zum Vorlesen ausgewählt.", Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                return@Column
            }
            st.error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp)) }
            val storiesOfBriefing = briefing?.takeIf { doc.kind == "briefing" && it.id == doc.refId }?.stories.orEmpty().associateBy { it.id }
            LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp)) {
                items(rows.size) { i ->
                    val (idx, text, heading) = rows[i]
                    if (heading) {
                        Column(Modifier.fillMaxWidth().clickable { Tts.seekSection(idx) }.padding(top = 14.dp, bottom = 4.dp)) {
                            Text(text, style = MaterialTheme.typography.titleMedium)
                            val refs = doc.sections.getOrNull(idx)?.storyIds.orEmpty().mapNotNull { storiesOfBriefing[it] }
                            if (refs.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                refs.forEach { r -> AssistChip(onClick = { onOpenStory(r.id) }, label = { Text(r.title, maxLines = 1, overflow = TextOverflow.Ellipsis) }) }
                            }
                        }
                    } else {
                        val cur = idx == st.index
                        Text(
                            text,
                            style = MaterialTheme.typography.bodyLarge,
                            fontWeight = if (cur) FontWeight.SemiBold else FontWeight.Normal,
                            color = if (cur) MaterialTheme.colorScheme.onPrimaryContainer else MaterialTheme.colorScheme.onSurface,
                            modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp)
                                .background(if (cur) MaterialTheme.colorScheme.primaryContainer else androidx.compose.ui.graphics.Color.Transparent, RoundedCornerShape(6.dp))
                                .clickable { Tts.seek(idx) }.padding(horizontal = 6.dp, vertical = 3.dp),
                        )
                    }
                }
            }
            HorizontalDivider()
            Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
                LinearProgressIndicator(progress = { if (st.total > 0) (st.index + 1f) / st.total else 0f }, modifier = Modifier.fillMaxWidth())
                Text(
                    "Satz ${st.index + 1} von ${st.total} · ca. ${"%.0f".format(doc.minutes / st.rate)} Min. gesamt",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp),
                )
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = Tts::prevSection) { Icon(SkipPrevIcon, "Voriger Abschnitt") }
                    IconButton(onClick = Tts::prev) { Icon(Replay5Icon, "Voriger Satz") }
                    IconButton(onClick = Tts::toggle, modifier = Modifier.size(64.dp)) {
                        Icon(if (st.playing) PauseIcon else Icons.Filled.PlayArrow, if (st.playing) "Pause" else "Abspielen", Modifier.size(44.dp))
                    }
                    IconButton(onClick = Tts::next) { Icon(Forward5Icon, "Nächster Satz") }
                    IconButton(onClick = Tts::nextSection) { Icon(SkipNextIcon, "Nächster Abschnitt") }
                }
                FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    RATES.forEach { r -> FilterChip(st.rate == r, { Tts.setRate(r) }, label = { Text("${r}×".replace('.', ',')) }) }
                    Box {
                        AssistChip(onClick = { voiceMenu = true }, label = { Text("Stimme") })
                        DropdownMenu(voiceMenu, { voiceMenu = false }) {
                            val voices = remember(voiceMenu) { Tts.voices() }
                            if (voices.isEmpty()) DropdownMenuItem(text = { Text("Keine deutschen Stimmen installiert") }, onClick = { voiceMenu = false })
                            voices.forEachIndexed { i, v ->
                                DropdownMenuItem(
                                    text = { Text("Stimme ${i + 1}" + (if (v.isNetworkConnectionRequired) " (online)" else "") + if (v.name == st.voice) "  ✓" else "") },
                                    onClick = { Tts.setVoice(v.name); voiceMenu = false },
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- Briefing-Karte auf der Startseite

@Composable
fun BriefingCard(vm: AppViewModel, onOpenList: () -> Unit, onPlay: () -> Unit) {
    val state by vm.briefings.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadBriefings() }
    val latest = (state as? Load.Ok)?.value?.firstOrNull { it.status == "done" }
    Card(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).clickable(onClick = onOpenList),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Row(Modifier.padding(start = 14.dp, end = 6.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(ListenIcon, null, tint = MaterialTheme.colorScheme.primary)
            Column(Modifier.weight(1f).padding(start = 12.dp)) {
                Text(if (latest == null) "Audio-Briefings" else (if (!latest.heard) "Neues Briefing · " else "Briefing · ") + relativeTime(latest.createdAt),
                    style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(latest?.title ?: "Noch keines – tippen für ein Briefing", style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            if (latest != null) IconButton(onClick = { vm.playBriefing(latest.id); onPlay() }) { Icon(Icons.Filled.PlayArrow, "Anhören") }
        }
    }
}

// ---------------------------------------------------------------- Briefings-Liste

private val PERIODS = listOf(3 to "3 Std.", 6 to "6 Std.", 12 to "12 Std.", 24 to "24 Std.", 72 to "3 Tage", 168 to "7 Tage")
private val LENGTHS = listOf(2, 3, 5, 8, 10)

@Composable
fun BriefingsScreen(vm: AppViewModel, onBack: () -> Unit, onPlay: () -> Unit, onSettings: () -> Unit) {
    val state by vm.briefings.collectAsStateWithLifecycle()
    var newOpen by rememberSaveable { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf<Long?>(null) }
    LaunchedEffect(Unit) { vm.loadBriefings() }
    Scaffold(topBar = { SimpleTopBar("Audio-Briefings", onBack) { IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, "Einstellungen") } } }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            OutlinedButton(onClick = { newOpen = true }, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)) { Text("Briefing für eigenen Zeitraum …") }
            when (val s = state) {
                Load.Loading -> Box(Modifier.fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> if (s.value.isEmpty()) {
                    Text("Noch keine Briefings. Sie entstehen automatisch zu den eingestellten Zeiten, wenn es Neues gibt.", Modifier.padding(24.dp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else LazyColumn(Modifier.fillMaxSize()) {
                    items(s.value, key = { it.id }) { b -> BriefingRow(b, onPlay = { vm.playBriefing(b.id); onPlay() }, onDelete = { confirmDelete = b.id }, onRetryOverBudget = { vm.retryBriefingOverBudget(b.id) }); HorizontalDivider() }
                }
            }
        }
    }
    if (newOpen) NewBriefingDialog(vm, onDismiss = { newOpen = false })
    confirmDelete?.let { id ->
        AlertDialog(onDismissRequest = { confirmDelete = null }, title = { Text("Briefing löschen?") },
            confirmButton = { TextButton(onClick = { vm.deleteBriefing(id); confirmDelete = null }) { Text("Löschen") } },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("Abbrechen") } })
    }
}

@Composable
private fun BriefingRow(b: BriefingSummary, onPlay: () -> Unit, onDelete: () -> Unit, onRetryOverBudget: () -> Unit = {}) {
    val ok = b.status == "done"
    Row(Modifier.fillMaxWidth().clickable(enabled = ok, onClick = onPlay).padding(start = 16.dp, end = 4.dp, top = 10.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(
                when (b.status) { "running" -> "Wird erstellt …"; "failed" -> "Fehlgeschlagen"; else -> b.title ?: "Briefing" },
                style = MaterialTheme.typography.bodyLarge, fontWeight = if (ok && !b.heard) FontWeight.SemiBold else FontWeight.Normal,
                color = if (b.status == "failed") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface, maxLines = 2, overflow = TextOverflow.Ellipsis,
            )
            Text(
                absoluteTime(b.createdAt) + " · " + (if (b.trigger == "manual") "eigener Zeitraum ab ${absoluteTime(b.periodStart)}" else "ab ${absoluteTime(b.periodStart)}") +
                    (if (ok) " · ~${b.minutes} Min." else "") + (if (b.costEur > 0) " · ${euro(b.costEur, 3)}" else "") + (if (ok && !b.heard) " · neu" else ""),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            b.error?.takeIf { b.status == "failed" }?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
            if (b.status == "failed" && isBudgetBlock(b.error)) OverBudgetButton(
                "Trotz Budget erstellen",
                "Das Tagesbudget der Briefings ist erreicht. Dieses Briefing trotzdem erstellen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.",
                onConfirm = onRetryOverBudget,
            )
        }
        if (b.status == "running") CircularProgressIndicator(Modifier.size(20.dp).padding(end = 8.dp), strokeWidth = 2.dp)
        if (ok) IconButton(onClick = onPlay) { Icon(Icons.Filled.PlayArrow, "Anhören") }
        IconButton(onClick = onDelete) { Icon(Icons.Filled.Delete, "Löschen", tint = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NewBriefingDialog(vm: AppViewModel, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    var hours by rememberSaveable { mutableIntStateOf(24) }
    var minutes by rememberSaveable { mutableIntStateOf(5) }
    var preview by remember { mutableStateOf<BriefingPreview?>(null) }
    var err by remember { mutableStateOf<String?>(null) }
    var model by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(hours, minutes) {
        preview = null; err = null
        vm.briefingPreview(hours, minutes).onSuccess { preview = it; if (model.isEmpty()) model = it.defaultModel }.onFailure { err = it.message }
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Briefing erstellen") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("Zeitraum bis jetzt", style = MaterialTheme.typography.labelMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { PERIODS.forEach { (h, l) -> FilterChip(hours == h, { hours = h }, label = { Text(l) }) } }
                Text("Länge", style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 6.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { LENGTHS.forEach { m -> FilterChip(minutes == m, { minutes = m }, label = { Text("$m Min.") }) } }
                Spacer(Modifier.size(8.dp))
                val p = preview
                when {
                    err != null -> Text(err!!, color = MaterialTheme.colorScheme.error)
                    p == null -> CircularProgressIndicator(Modifier.size(24.dp))
                    p.stories == 0 && p.dossiers == 0 -> Text("Im Zeitraum gibt es keine neuen Meldungen.")
                    else -> {
                        Text("${p.stories} Storys" + (if (p.dossiers > 0) " · ${p.dossiers} Dossier-Stände" else "") + " · Restbudget heute ${euro(p.budgetRemainingEur)}",
                            style = MaterialTheme.typography.bodySmall)
                        ModelQuotePicker(p.quotes, model, p.defaultModel) { model = it }
                    }
                }
            }
        },
        confirmButton = {
            val q = preview?.quotes?.firstOrNull { it.model == model }
            Button(
                onClick = {
                    busy = true
                    scope.launch { vm.createBriefing(hours, minutes, model, q?.withinBudget == false).onSuccess { onDismiss() }.onFailure { err = it.message; busy = false } }
                },
                enabled = q != null && q.creditOk && !busy && (preview?.apiKeyConfigured == true),
            ) { Text(if (q != null && !q.withinBudget) "Trotz Budget (≈ ${euro(q.expectedEur, 3)})" else "Erstellen" + (q?.let { " (≈ ${euro(it.expectedEur, 3)})" } ?: "")) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Abbrechen") } },
    )
}

// ---------------------------------------------------------------- Einstellungen

private val CATEGORIES = listOf("Politik Deutschland", "International", "Wirtschaft", "Gesellschaft", "Wissenschaft & Technik", "Kultur & Medien", "Sport", "Panorama")
private val B_INTERVALS = listOf(0 to "Feste Uhrzeiten", 1 to "stündlich", 2 to "alle 2 Std.", 3 to "alle 3 Std.", 4 to "alle 4 Std.", 6 to "alle 6 Std.")

@Composable
fun BriefingSettingsScreen(vm: AppViewModel, onBack: () -> Unit) {
    val state by vm.briefingConfig.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadBriefingConfig() }
    Scaffold(topBar = { SimpleTopBar("Audio-Briefings", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> BriefingForm(vm, s.value.settings, s.value.status)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun BriefingForm(vm: AppViewModel, init: BriefingSettings, st: net.jandev.parallax.data.BriefingStatus) {
    val scope = rememberCoroutineScope()
    var enabled by rememberSaveable { mutableStateOf(init.enabled) }
    var interval by rememberSaveable { mutableIntStateOf(init.intervalH) }
    var times by rememberSaveable { mutableStateOf(init.times.joinToString(", ")) }
    var from by rememberSaveable { mutableStateOf(init.fromHour.toString()) }
    var to by rememberSaveable { mutableStateOf(init.toHour.toString()) }
    var minutes by rememberSaveable { mutableIntStateOf(init.minutes) }
    var cats by rememberSaveable { mutableStateOf(init.categories.toSet()) }
    var dossiers by rememberSaveable { mutableStateOf(init.dossiers) }
    var favorites by rememberSaveable { mutableStateOf(init.favorites) }
    var model by rememberSaveable { mutableStateOf(init.model) }
    var budget by rememberSaveable { mutableStateOf(init.dailyBudgetEur.toString().replace('.', ',')) }
    var msg by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        Text(
            "Ein KI-Modell schreibt zu den eingestellten Zeiten ein neutrales Nachrichten-Briefing über alles seit dem letzten Briefing – " +
                "mit den unterschiedlichen Darstellungen der Bubbles. Die App liest es mit der Sprachausgabe des Handys vor und meldet, wenn es bereit ist. " +
                "Ohne Neuigkeiten entsteht kein Briefing.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Card(Modifier.fillMaxWidth().padding(top = 12.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
            Column(Modifier.padding(12.dp)) {
                st.nextRunAt?.let { Text("Nächstes Briefing: ${absoluteTime(it)}", style = MaterialTheme.typography.bodyMedium) }
                st.lastRunAt?.let { Text("Letztes: ${absoluteTime(it)} · ${st.lastStatus ?: ""}", style = MaterialTheme.typography.bodySmall) }
                Text("Heute ${euro(st.spentTodayEur, 3)}" + (st.costPerBriefingEur?.let { " · ≈ ${euro(it, 3)} je Briefing" } ?: "") + " · ${st.runsPerDay} je Tag",
                    style = MaterialTheme.typography.bodySmall)
            }
        }
        Row(Modifier.fillMaxWidth().clickable { enabled = !enabled }.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Automatische Briefings", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            Switch(enabled, { enabled = it })
        }
        SectionLabel("Zeitplan")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { B_INTERVALS.forEach { (h, l) -> FilterChip(interval == h, { interval = h }, label = { Text(l) }) } }
        if (interval == 0) {
            OutlinedTextField(times, { times = it }, label = { Text("Uhrzeiten, z. B. 07:00, 12:30, 18:00") }, singleLine = true, modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
        } else Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 4.dp)) {
            NumField("Von (Uhr)", from, Modifier.weight(1f), decimal = false) { from = it }
            NumField("Bis (Uhr)", to, Modifier.weight(1f), decimal = false) { to = it }
        }
        SectionLabel("Länge")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { LENGTHS.forEach { m -> FilterChip(minutes == m, { minutes = m }, label = { Text("$m Min.") }) } }
        SectionLabel("Umfang")
        Text("Ressorts (keine Auswahl = alle)", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            CATEGORIES.forEach { c -> FilterChip(c in cats, { cats = if (c in cats) cats - c else cats + c }, label = { Text(c) }) }
        }
        Row(Modifier.fillMaxWidth().clickable { dossiers = !dossiers }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Neue Dossier-Stände aufnehmen", modifier = Modifier.weight(1f)); Switch(dossiers, { dossiers = it })
        }
        Row(Modifier.fillMaxWidth().clickable { favorites = !favorites }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Lieblingsthemen bevorzugen", modifier = Modifier.weight(1f)); Switch(favorites, { favorites = it })
        }
        SectionLabel("Modell & Budget")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) { MODEL_NAMES.forEach { (id, n) -> FilterChip(model == id, { model = id }, label = { Text(n) }) } }
        Text("Sonnet: ≈ 3–5 Cent je 5-Minuten-Briefing, Haiku: unter 1 Cent.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        NumField("Höchstens € pro Tag (nur Briefings)", budget, Modifier.fillMaxWidth().padding(top = 6.dp)) { budget = it }
        msg?.let { Text(it, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 8.dp)) }
        Button(
            onClick = {
                scope.launch {
                    val b = BriefingSettings(
                        enabled, times.split(',', ' ', ';').map { it.trim() }.filter { it.isNotEmpty() }.map { if (it.length == 4 && it[1] == ':') "0$it" else it },
                        interval, from.toIntOrNull()?.coerceIn(0, 23) ?: 7, to.toIntOrNull()?.coerceIn(1, 24) ?: 22, minutes, cats.toList(), dossiers, favorites, model,
                        budget.replace(',', '.').toDoubleOrNull()?.coerceIn(0.0, 5.0) ?: 0.15,
                    )
                    msg = vm.saveBriefingSettings(b).fold({ "Gespeichert" }, { "Fehler: ${it.message}" })
                }
            },
            modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp),
        ) { Text("Speichern") }
    }
}

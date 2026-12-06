package net.jandev.parallax.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.Favorite
import net.jandev.parallax.data.FavoriteUpdate
import net.jandev.parallax.data.TopicPreview
import net.jandev.parallax.data.TopicRequest

private val EVERY = listOf(6 to "6 h", 12 to "12 h", 24 to "täglich", 48 to "alle 2 Tage", 168 to "wöchentlich")
private val EFFORTS = listOf("" to "Standard", "low" to "Niedrig", "medium" to "Mittel", "high" to "Hoch")

fun everyLabel(h: Int) = EVERY.firstOrNull { it.first == h }?.second ?: "alle $h h"

/** Kurzbeschreibung der Automatik eines Themas für Listen. */
fun favoriteAutoSummary(f: Favorite): String? = listOfNotNull(
    if (f.autoStories) "Storys automatisch (${f.storyModel?.let { modelName(it) } ?: "Standardmodell"})" else null,
    if (f.autoReport) "Lagebericht ${everyLabel(f.reportEveryH)} ab ${f.reportHour} Uhr" else null,
).joinToString(" · ").ifBlank { null }

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ModelChips(selected: String, defaultModel: String?, onSelect: (String) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(selected = selected.isEmpty(), onClick = { onSelect("") }, label = { Text("Standard" + (defaultModel?.let { " (${modelName(it)})" } ?: "")) })
        MODEL_NAMES.forEach { (id, name) ->
            FilterChip(selected = selected == id, onClick = { onSelect(id) }, label = { Text(name.removePrefix("Claude ")) })
        }
    }
}

@Composable
private fun SwitchRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

@Composable
private fun Hint(text: String) =
    Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun TopicSettingsScreen(vm: AppViewModel, favId: Long, onBack: () -> Unit, onFeed: (String) -> Unit, onAnalyzeNow: () -> Unit, onOpenTopic: (Long) -> Unit) {
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val llm by vm.llm.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadFavorites(); if (llm !is Load.Ok) vm.loadLlm() }
    val f = favorites.firstOrNull { it.id == favId }
    Scaffold(topBar = { SimpleTopBar(f?.label ?: f?.query ?: "Thema", onBack) }) { pad ->
        if (f == null) {
            Text("Thema nicht gefunden.", Modifier.padding(pad).padding(24.dp))
            return@Scaffold
        }
        val settings = (llm as? Load.Ok)?.value
        TopicSettingsForm(vm, f, settings?.first?.primaryModel, settings?.second?.associate { it.id to it.estEurPerAnalysis } ?: emptyMap(), Modifier.padding(pad), onFeed, onAnalyzeNow, onOpenTopic, onBack)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TopicSettingsForm(
    vm: AppViewModel,
    f: Favorite,
    defaultModel: String?,
    perStory: Map<String, Double>,
    modifier: Modifier,
    onFeed: (String) -> Unit,
    onAnalyzeNow: () -> Unit,
    onOpenTopic: (Long) -> Unit,
    onDeleted: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var label by remember(f.id) { mutableStateOf(f.label ?: "") }
    var query by remember(f.id) { mutableStateOf(f.query) }
    var days by remember(f.id) { mutableStateOf(f.days) }
    var autoStories by remember(f.id) { mutableStateOf(f.autoStories) }
    var storyModel by remember(f.id) { mutableStateOf(f.storyModel ?: "") }
    var storyEffort by remember(f.id) { mutableStateOf(f.storyEffort ?: "") }
    var minSrc by remember(f.id) { mutableStateOf(f.storyMinSources.toString()) }
    var perDay by remember(f.id) { mutableStateOf(f.storyPerDay.toString()) }
    var autoReport by remember(f.id) { mutableStateOf(f.autoReport) }
    var every by remember(f.id) { mutableStateOf(f.reportEveryH) }
    var hour by remember(f.id) { mutableStateOf(f.reportHour.toString()) }
    var depth by remember(f.id) { mutableStateOf(f.reportDepth) }
    var reportModel by remember(f.id) { mutableStateOf(f.reportModel ?: "") }
    var status by remember { mutableStateOf<String?>(null) }
    var preview by remember { mutableStateOf<TopicPreview?>(null) }

    // Kostenangebot für einen Lagebericht (kostenlos: Artikelsuche + Token-Zählung)
    LaunchedEffect(autoReport, query, days, depth) {
        preview = null
        if (autoReport && query.trim().length >= 2) vm.previewTopic(TopicRequest(query.trim(), days, depth)).onSuccess { preview = it }
    }

    Column(modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        SectionLabel("Thema")
        OutlinedTextField(label, { label = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(query, { query = it }, label = { Text("Suchbegriffe") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        Hint("Alle Wörter müssen vorkommen (Wortanfänge genügen: „Ukrain“ findet auch „Ukrainekrieg“).")
        Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { onFeed("favorite:${f.id}") }) { Text("Im Feed zeigen") }
            OutlinedButton(onClick = { vm.topicDraft = f.query to f.days; onAnalyzeNow() }) { Text("Jetzt analysieren") }
        }

        SectionLabel("Storys automatisch analysieren")
        SwitchRow(
            "Storys zu diesem Thema",
            "Jede aktuelle Story zum Thema – auch wenn sie keine Top-Story ist – mit eigenen Einstellungen. Läuft im Zeitfenster/Takt der allgemeinen Automatik.",
            autoStories,
        ) { autoStories = it }
        if (autoStories) {
            Text("Modell", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            ModelChips(storyModel, defaultModel) { storyModel = it }
            Text("Gründlichkeit", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                EFFORTS.forEach { (k, l) -> FilterChip(selected = storyEffort == k, onClick = { storyEffort = k }, label = { Text(l) }) }
            }
            Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                NumField("Max. pro Tag", perDay, Modifier.weight(1f), decimal = false) { perDay = it }
                NumField("Min. Quellen", minSrc, Modifier.weight(1f), decimal = false) { minSrc = it }
            }
            val est = perStory[storyModel.ifEmpty { defaultModel ?: "" }]
            val n = perDay.toIntOrNull()
            Hint(
                "Heute bereits ${f.storiesToday} analysiert." +
                    (if (est != null && n != null) " Je Analyse ≈ ${euro(est, 3)}, höchstens ca. ${euro(est * n)} pro Tag (Gründlichkeit „Hoch“ kostet mehr)." else "") +
                    if (storyModel.isEmpty()) " Mit „Standard“ wechselt ab der Warnschwelle auf das Fallback-Modell." else " Festes Modell: Budget-Grenze gilt trotzdem.",
            )
        }

        SectionLabel("Regelmäßiger Lagebericht")
        SwitchRow(
            "Themen-Analyse automatisch",
            "Fasst alle Artikel des Zeitraums über alle Bubbles zusammen: Lage, Zeitachse, Fakten, Narrative, Blindspots.",
            autoReport,
        ) { autoReport = it }
        if (autoReport) {
            Text("Häufigkeit", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                EVERY.forEach { (h, l) -> FilterChip(selected = every == h, onClick = { every = h }, label = { Text(l) }) }
            }
            NumField("Uhrzeit (Stunde)", hour, Modifier.fillMaxWidth().padding(top = 8.dp), decimal = false) { hour = it }
            Text("Zeitraum", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(1 to "24 h", 7 to "7 Tage", 30 to "30 Tage").forEach { (d, l) -> FilterChip(selected = days == d, onClick = { days = d }, label = { Text(l) }) }
            }
            Text("Umfang", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                DEPTH_LABEL.forEach { (k, l) -> FilterChip(selected = depth == k, onClick = { depth = k }, label = { Text(l) }) }
            }
            Text("Modell", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp, bottom = 4.dp))
            ModelChips(reportModel, defaultModel) { reportModel = it }
            val p = preview
            val q = p?.quotes?.firstOrNull { it.model == reportModel.ifEmpty { defaultModel ?: "" } }
            Hint(
                when {
                    p == null -> "Berechne Kosten …"
                    p.selectedArticles == 0 -> "Derzeit keine passenden Artikel im Zeitraum."
                    q == null -> ""
                    else -> "Derzeit ${p.selectedArticles} Artikel aus ${p.sources} Quellen. Je Bericht ≈ ${euro(q.expectedEur, 3)} (höchstens ${euro(q.maxEur, 3)}), " +
                        "≈ ${euro(q.expectedEur * 720.0 / every)} im Monat. Budget-Grenze und Guthaben gelten."
                },
            )
            f.nextReportAt?.let { Hint("Nächster Bericht: ${absoluteTime(it)}") }
            f.lastReportId?.let { id ->
                TextButton(onClick = { onOpenTopic(id) }) { Text("Letzten Bericht öffnen" + (f.lastReportStatus?.let { " (${topicStatus(it)})" } ?: "")) }
            }
        }

        Spacer(Modifier.height(16.dp))
        Button(
            onClick = {
                val h = hour.toIntOrNull(); val ms = minSrc.toIntOrNull(); val pd = perDay.toIntOrNull()
                if (query.trim().length < 2 || h == null || h !in 0..23 || ms == null || ms < 2 || pd == null || pd !in 1..100) {
                    status = "Bitte gültige Werte eingeben (Stunde 0–23, mind. 2 Quellen, 1–100 pro Tag)"
                } else {
                    scope.launch {
                        status = vm.updateFavorite(
                            f.id,
                            FavoriteUpdate(query.trim(), label.trim(), days, autoStories, storyModel, storyEffort, ms, pd, autoReport, every, h, depth, reportModel),
                        ).fold({ "Gespeichert" }, { it.message ?: "Fehler" })
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Speichern") }
        status?.let { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp)) }
        TextButton(onClick = { vm.deleteFavorite(f.id); onDeleted() }, modifier = Modifier.padding(top = 8.dp)) {
            Text("Thema aus Favoriten entfernen", color = MaterialTheme.colorScheme.error)
        }
        Spacer(Modifier.height(32.dp))
    }
}

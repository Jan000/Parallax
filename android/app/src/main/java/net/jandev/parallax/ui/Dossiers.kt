package net.jandev.parallax.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.PrimaryTabRow
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.Dossier
import net.jandev.parallax.data.DossierDetail
import net.jandev.parallax.data.DossierIn
import net.jandev.parallax.data.MatchResult
import net.jandev.parallax.data.MatchTest
import net.jandev.parallax.data.TickerItem
import net.jandev.parallax.data.TopicArticle

private fun JsonElement.str(k: String): String? = ((this as? JsonObject)?.get(k) as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }
private fun JsonElement.list(k: String): List<JsonElement> = ((this as? JsonObject)?.get(k) as? JsonArray)?.toList() ?: emptyList()
private fun JsonElement.ids(): List<Long> = list("article_ids").mapNotNull { it.jsonPrimitive.content.toLongOrNull() }
private fun JsonElement.isNew(): Boolean = str("new") == "true"

val INTERVALS = listOf(6 to "6 h", 12 to "12 h", 24 to "täglich", 48 to "2 Tage", 168 to "wöchentl.")
private val EFFORTS = listOf("" to "Standard", "low" to "Knapp", "medium" to "Mittel", "high" to "Gründlich")

fun intervalLabel(h: Int) = INTERVALS.firstOrNull { it.first == h }?.second ?: "$h h"

fun dossierStatus(s: String?, detail: String?): String? = when (s) {
    null, "ok" -> null
    "running" -> "Update läuft …"
    "no_news" -> "Letzter Lauf: keine neuen Artikel – kein Update nötig"
    "blocked" -> "Letztes Update gesperrt: ${detail ?: "Budget/Guthaben"}"
    "refused" -> "Letztes Update abgelehnt: ${detail ?: ""}"
    "truncated" -> "Letztes Update unvollständig: ${detail ?: ""}"
    else -> "Letztes Update fehlgeschlagen: ${detail ?: s}"
}

// ---------------- Liste ----------------

@Composable
fun DossierListScreen(vm: AppViewModel, onBack: () -> Unit, onOpen: (Long) -> Unit, onNew: () -> Unit) {
    val state by vm.dossiers.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadDossiers() }
    Scaffold(
        topBar = { SimpleTopBar("Dossiers", onBack) { IconButton(onClick = { vm.loadDossiers() }) { Icon(Icons.Filled.Refresh, "Aktualisieren") } } },
        floatingActionButton = {
            androidx.compose.material3.ExtendedFloatingActionButton(onClick = onNew, icon = { Icon(Icons.Filled.Add, null) }, text = { Text("Neues Dossier") })
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> if (s.value.isEmpty()) {
                    Column(Modifier.padding(24.dp)) {
                        Text("Noch keine Dossiers.", style = MaterialTheme.typography.titleMedium)
                        Text(
                            "Ein Dossier verfolgt ein Thema dauerhaft: Der Live-Ticker sammelt passende Artikel sofort und kostenlos, " +
                                "das lebende Dossier fasst in festen Abständen per KI zusammen, was sich seit dem letzten Stand geändert hat.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(top = 8.dp),
                        )
                        Button(onClick = onNew, modifier = Modifier.padding(top = 16.dp)) { Text("Dossier anlegen") }
                    }
                } else LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 96.dp)) {
                    items(s.value, key = { it.id }) { d -> DossierRow(d) { onOpen(d.id) }; HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant) }
                }
            }
        }
    }
}

@Composable
private fun DossierRow(d: Dossier, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(d.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            if (d.ticker24h > 0) Tag("+${d.ticker24h} in 24 h", MaterialTheme.colorScheme.primary)
            if (!d.active) Tag("pausiert")
        }
        d.latestSummary?.let { Text(it, style = MaterialTheme.typography.bodyMedium, maxLines = 3, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp)) }
        Text(
            buildString {
                append("${d.tickerTotal} Artikel im Ticker")
                append(" · ").append(d.latestVersion?.let { v -> "Stand $v · ${d.latestAt?.let(::relativeTime) ?: ""}" } ?: "noch kein Stand")
                append(" · ").append(if (d.autoUpdate) "Update ${intervalLabel(d.updateIntervalH)}" else "nur manuell")
            },
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp),
        )
        dossierStatus(d.lastUpdateStatus, d.lastUpdateDetail)?.takeIf { d.lastUpdateStatus != "no_news" }?.let {
            Text(it, style = MaterialTheme.typography.labelSmall, color = if (d.lastUpdateStatus == "running") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
        }
    }
}

// ---------------- Anlegen / Bearbeiten ----------------

private fun splitList(s: String) = s.split(',', ';', '\n').map { it.trim() }.filter { it.isNotEmpty() }

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DossierEditScreen(vm: AppViewModel, dossierId: Long?, onBack: () -> Unit, onSaved: (Long) -> Unit, onDeleted: () -> Unit) {
    val existing = (vm.dossier.collectAsStateWithLifecycle().value as? Load.Ok)?.value?.takeIf { it.id == dossierId }
    val init = existing?.toInput() ?: DossierIn("", "", emptyList(), emptyList(), "", 0.87, true, true, 24, 7, "", "", 40, 14)
    val scope = rememberCoroutineScope()
    var name by rememberSaveable { mutableStateOf(init.name) }
    var description by rememberSaveable { mutableStateOf(init.description) }
    var keywords by rememberSaveable { mutableStateOf(init.keywords.joinToString(", ")) }
    var entities by rememberSaveable { mutableStateOf(init.entities.joinToString(", ")) }
    var seed by rememberSaveable { mutableStateOf(init.seedText) }
    var threshold by rememberSaveable { mutableStateOf(init.matchThreshold.toFloat()) }
    var active by rememberSaveable { mutableStateOf(init.active) }
    var auto by rememberSaveable { mutableStateOf(init.autoUpdate) }
    var interval by rememberSaveable { mutableIntStateOf(init.updateIntervalH) }
    var hour by rememberSaveable { mutableStateOf(init.updateHour.toString()) }
    var model by rememberSaveable { mutableStateOf(init.model) }
    var effort by rememberSaveable { mutableStateOf(init.effort) }
    var maxArticles by rememberSaveable { mutableStateOf(init.maxArticles.toString()) }
    var days by rememberSaveable { mutableStateOf(init.daysInitial.toString()) }
    var advanced by rememberSaveable { mutableStateOf(seed.isNotBlank()) }
    var test by remember { mutableStateOf<Result<MatchResult>?>(null) }
    var testing by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }

    fun input() = DossierIn(
        name.trim(), description.trim(), splitList(keywords), splitList(entities), seed.trim(), threshold.toDouble(), active, auto, interval,
        hour.toIntOrNull()?.coerceIn(0, 23) ?: 7, model, effort, maxArticles.toIntOrNull()?.coerceIn(5, 120) ?: 40, days.toIntOrNull()?.coerceIn(1, 90) ?: 14,
    )

    Scaffold(topBar = {
        SimpleTopBar(if (dossierId == null) "Neues Dossier" else "Dossier bearbeiten", onBack) {
            if (dossierId != null) TextButton(onClick = { confirmDelete = true }) { Text("Löschen", color = MaterialTheme.colorScheme.error) }
        }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(description, { description = it }, label = { Text("Worum geht es? (optional)") }, minLines = 2, modifier = Modifier.fillMaxWidth().padding(top = 8.dp))

            SectionLabel("Welche Artikel gehören dazu?")
            Text(
                "Ein Artikel kommt in den Ticker, wenn ein Stichwort in Titel/Vorspann steht, eine der Personen/Organisationen/Orte erkannt wurde " +
                    "oder er inhaltlich ähnlich genug zu Name und Beschreibung ist. Kostenlos, ohne KI.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            OutlinedTextField(keywords, { keywords = it; test = null }, label = { Text("Stichwörter, kommagetrennt") }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            OutlinedTextField(entities, { entities = it; test = null }, label = { Text("Personen, Organisationen, Orte (optional)") }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            Text("Ähnlichkeits-Schwelle: ${"%.2f".format(threshold)} – " + when {
                threshold < 0.85 -> "weit (viele, auch lose verwandte Artikel)"
                threshold < 0.89 -> "ausgewogen"
                else -> "eng (nur sehr ähnliche Artikel)"
            }, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 10.dp))
            Slider(threshold, { threshold = (it * 100).toInt() / 100f; test = null }, valueRange = 0.80f..0.95f, steps = 14)
            TextButton(onClick = { advanced = !advanced }) { Text(if (advanced) "Eigenen Vergleichstext ausblenden" else "Eigener Vergleichstext für die Ähnlichkeit …") }
            if (advanced) OutlinedTextField(seed, { seed = it; test = null }, label = { Text("Vergleichstext (leer = Name + Beschreibung + Stichwörter)") }, minLines = 2, modifier = Modifier.fillMaxWidth())

            OutlinedButton(
                onClick = {
                    testing = true
                    scope.launch {
                        val i = input()
                        test = vm.testMatch(MatchTest(i.keywords, i.entities, i.seedText, i.name, i.description, i.matchThreshold, 7))
                        testing = false
                    }
                },
                enabled = !testing && (name.isNotBlank() || keywords.isNotBlank()),
                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
            ) { Text(if (testing) "Prüfe …" else "Treffer der letzten 7 Tage testen") }
            test?.let { r ->
                r.onFailure { Text(it.message ?: "Fehler", color = MaterialTheme.colorScheme.error) }
                r.onSuccess { m -> MatchPreview(m) }
            }

            SectionLabel("Lebendes Dossier (KI)")
            SwitchRow("Automatisch aktualisieren", "Fasst zusammen, was seit dem letzten Stand neu ist. Ohne neue Artikel kein Update, keine Kosten.", auto) { auto = it }
            if (auto) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    INTERVALS.forEach { (h, l) -> FilterChip(interval == h, { interval = h }, label = { Text(l) }) }
                }
                if (interval >= 24) NumField("Uhrzeit (0–23)", hour, Modifier.width(140.dp), decimal = false) { hour = it }
            }
            Text("Modell", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 10.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                FilterChip(model == "", { model = "" }, label = { Text("Standard") })
                MODEL_NAMES.forEach { (id, n) -> FilterChip(model == id, { model = id }, label = { Text(n) }) }
            }
            Text("Gründlichkeit", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 6.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                EFFORTS.forEach { (id, n) -> FilterChip(effort == id, { effort = id }, label = { Text(n) }) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                NumField("Max. Artikel je Update", maxArticles, Modifier.weight(1f), decimal = false) { maxArticles = it }
                NumField("Rückblick beim 1. Stand (Tage)", days, Modifier.weight(1f), decimal = false) { days = it }
            }
            Text(
                "Mehr Artikel = vollständigeres Bild, aber höhere Kosten (ca. 700 Eingabe-Tokens je Artikel). Vor jedem manuellen Update siehst du die genauen Kosten.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp),
            )
            SwitchRow("Live-Ticker aktiv", "Neue Artikel laufend zuordnen", active) { active = it }

            error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
            Button(
                onClick = {
                    saving = true; error = null
                    scope.launch {
                        vm.saveDossier(dossierId, input()).onSuccess { onSaved(it.id) }.onFailure { error = it.message }
                        saving = false
                    }
                },
                enabled = !saving && name.trim().length >= 2,
                modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp),
            ) { Text(if (saving) "Speichere …" else if (dossierId == null) "Anlegen" else "Speichern") }
        }
    }
    if (confirmDelete && dossierId != null) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Dossier löschen?") },
        text = { Text("Ticker und alle Stände werden gelöscht.") },
        confirmButton = { TextButton(onClick = { confirmDelete = false; vm.deleteDossier(dossierId); onDeleted() }) { Text("Löschen") } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Abbrechen") } },
    )
}

@Composable
private fun SwitchRow(title: String, sub: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clickable { onChange(!checked) }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(sub, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked, onChange)
    }
}

@Composable
private fun MatchPreview(m: MatchResult) {
    Card(Modifier.fillMaxWidth().padding(top = 8.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Column(Modifier.padding(12.dp)) {
            Text("${m.total} Artikel in 7 Tagen (≈ ${"%.0f".format(m.total / 7.0)} pro Tag)", style = MaterialTheme.typography.titleSmall)
            if (m.byReason.isNotEmpty()) Text(m.byReason.entries.joinToString(" · ") { "${it.key}: ${it.value}" }, style = MaterialTheme.typography.labelSmall)
            m.sample.take(8).forEach { h ->
                Text("• ${h.sourceName}: ${h.title}", style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp))
            }
            if (m.semanticOnly.isNotEmpty()) {
                Text("Nur über Ähnlichkeit gefunden (Schwelle prüfen):", style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 8.dp))
                m.semanticOnly.take(5).forEach { h ->
                    Text("• ${"%.2f".format(h.sim)} ${h.sourceName}: ${h.title}", style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}

// ---------------- Detail ----------------

@Composable
fun DossierDetailScreen(vm: AppViewModel, onBack: () -> Unit, onEdit: (Long) -> Unit, onOpenStory: (Long) -> Unit, onAsk: (id: Long, title: String) -> Unit = { _, _ -> }) {
    val state by vm.dossier.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val d = (state as? Load.Ok)?.value
    // Live-Verbindung nur, solange der Bildschirm sichtbar ist
    DisposableEffect(d?.id) {
        if (d != null) vm.startLive()
        onDispose { vm.stopLive() }
    }
    Scaffold(topBar = {
        SimpleTopBar("Dossier", onBack) {
            if (d?.current != null) ShareMenu(d.name, pdf = { vm.exportPdf("/dossiers/${d.id}/export.pdf?version=${d.current.version}") }) { level -> dossierShareText(d, bubbles, level) }
            if (d?.current != null) ListenButton { vm.listen("dossier", d.id) }
            if (d != null) IconButton(onClick = { onAsk(d.id, d.name) }) { Icon(ChatIcon, "Fragen") }
            if (d != null) {
                var menu by remember { mutableStateOf(false) }
                Box {
                    IconButton(onClick = { menu = true }) { Icon(Icons.Filled.MoreVert, "Mehr") }
                    androidx.compose.material3.DropdownMenu(menu, { menu = false }) {
                        androidx.compose.material3.DropdownMenuItem(
                            text = { Text(if (d.notify) "Benachrichtigung ausschalten" else "Bei neuem Stand benachrichtigen") },
                            leadingIcon = { Icon(if (d.notify) BellIcon else BellOffIcon, null) },
                            onClick = { menu = false; vm.setDossierNotify(d.id, !d.notify) },
                        )
                        androidx.compose.material3.DropdownMenuItem(
                            text = { Text("Bearbeiten") }, leadingIcon = { Icon(Icons.Filled.Edit, null) },
                            onClick = { menu = false; onEdit(d.id) },
                        )
                    }
                }
            }
        }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> Box(Modifier.fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> {
                    val ticker by vm.ticker.collectAsStateWithLifecycle()
                    // Name als eigene Überschrift: in der Leiste wird er von den Symbolen auf ein Wort gekürzt
                    Text(s.value.name, style = MaterialTheme.typography.titleLarge, maxLines = 2,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                        modifier = Modifier.padding(start = 16.dp, end = 16.dp, bottom = 8.dp))
                    PrimaryTabRow(selectedTabIndex = tab, containerColor = MaterialTheme.colorScheme.background) {
                        Tab(tab == 0, { tab = 0 }, text = { Text("Lage") })
                        Tab(tab == 1, { tab = 1 }, text = { Text("Zeitachse") })
                        Tab(tab == 2, { tab = 2 }, text = {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                LiveDot(ticker.live)
                                Spacer(Modifier.width(6.dp))
                                Text("Ticker" + if (s.value.ticker24h > 0) " +${s.value.ticker24h}" else "")
                            }
                        })
                    }
                    when (tab) {
                        0 -> LageTab(vm, s.value, bubbles)
                        1 -> TimelineTab(s.value)
                        else -> TickerTab(vm, ticker, bubbles, onOpenStory)
                    }
                }
            }
        }
    }
}

@Composable
private fun LiveDot(live: Boolean) {
    Box(Modifier.size(8.dp).background(if (live) Color(0xFFE5484D) else MaterialTheme.colorScheme.outline, CircleShape))
}

@Composable
private fun NewTag() = Text(
    "NEU", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onPrimary,
    modifier = Modifier.background(MaterialTheme.colorScheme.primary, MaterialTheme.shapes.extraSmall).padding(horizontal = 4.dp),
)

@Composable
private fun LageTab(vm: AppViewModel, d: DossierDetail, bubbles: List<Bubble>) {
    val ctx = LocalContext.current
    val arts = d.articles.associateBy { it.id }
    val bySlug = bubbles.associateBy { it.slug }
    val progress by vm.progress.collectAsStateWithLifecycle()
    val v = d.current
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        Spacer(Modifier.height(10.dp))
        if (v != null) {
            val latest = v.version == (d.versions.firstOrNull()?.version ?: v.version)
            val running = d.lastUpdateStatus == "running"
            AnalysisStamp(
                label = "Dossier-Stand ${v.version}",
                analyzedAt = v.createdAt,
                model = v.model,
                basis = "${v.newArticleCount} neue Artikel ausgewertet; Belege: " +
                    basisText(d.articles.size, d.articles.map { it.sourceName }.distinct().size, d.articles.minOfOrNull { it.publishedAt ?: "9" }, d.articles.maxOfOrNull { it.publishedAt ?: "" }),
                newCount = if (latest && !running) d.newSinceCurrent else 0,
                newSources = 0,
                newerHint = if (!latest) "Es gibt einen neueren Stand (Stand ${d.versions.first().version})." else null,
                extra = v.costEur?.let { "Kosten dieses Stands: ${euro(it, 3)}" },
                // „Jetzt aktualisieren“ bietet das UpdatePanel darunter an – hier nur der Sprung zum neuesten Stand
                actionLabel = if (!latest) "Neuesten Stand öffnen" else null,
                onAction = if (!latest) ({ vm.openDossier(d.id) }) else null,
            )
            if (d.versions.size > 1) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) { VersionMenu(d) { vm.openDossier(d.id, it) } }
        }
        Text(
            buildString {
                append("${d.tickerTotal} Artikel im Ticker · ")
                append(if (d.autoUpdate) "Update ${intervalLabel(d.updateIntervalH)}" + (d.nextUpdateAt?.let { ", nächstes ${absoluteTime(it)}" } ?: "") else "Updates nur manuell")
            },
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        UpdatePanel(vm, d, progress)

        if (v == null) {
            if (d.lastUpdateStatus != "running") Text(
                "Noch kein Stand. Der erste Stand fasst die Artikel der letzten ${d.daysInitial} Tage zusammen; danach werden nur noch Änderungen eingearbeitet.",
                style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 12.dp),
            )
            return@Column
        }
        SectionLabel("Aktueller Stand")
        Text(v.statusSummary, style = MaterialTheme.typography.bodyLarge)

        if (v.changesSinceLast.isNotEmpty()) {
            SectionLabel(if (v.version == 1) "Wichtigste Entwicklungen" else "Neu seit dem letzten Stand")
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.35f))) {
                Column(Modifier.padding(12.dp)) {
                    v.changesSinceLast.forEach { c -> Bullet(c.str("text") ?: "", c, arts) { openUrl(ctx, it) } }
                }
            }
        }
        if (v.confirmedFacts.isNotEmpty()) {
            SectionLabel("Gesicherte Fakten")
            v.confirmedFacts.forEach { f -> Bullet(f.str("text") ?: "", f, arts, isNew = f.isNew() && v.version > 1) { openUrl(ctx, it) } }
        }
        if (v.contestedNarratives.isNotEmpty()) {
            SectionLabel("Umstrittene Narrative")
            v.contestedNarratives.forEach { n ->
                Column(Modifier.padding(vertical = 6.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (n.isNew() && v.version > 1) { NewTag(); Spacer(Modifier.width(6.dp)) }
                        Text(n.str("claim") ?: "", style = MaterialTheme.typography.titleSmall)
                    }
                    n.list("positions").forEach { p ->
                        val b = bySlug[p.str("bubble")]
                        Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min).padding(top = 4.dp)) {
                            Box(Modifier.width(3.dp).fillMaxHeight().background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
                            Spacer(Modifier.width(8.dp))
                            Column {
                                Text(b?.name ?: (p.str("bubble") ?: ""), style = MaterialTheme.typography.labelMedium)
                                Text(p.str("position") ?: "", style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    }
                    SourceLinks(n, arts) { openUrl(ctx, it) }
                }
            }
        }
        if (v.openQuestions.isNotEmpty()) {
            SectionLabel("Offene Fragen")
            v.openQuestions.forEach { Text("– $it", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(vertical = 2.dp)) }
        }
        ThinkingSection(v.thinking, null) { Result.failure(IllegalStateException()) }
        SectionLabel("Quellen dieses Stands (${d.articles.size})")
        d.articles.sortedByDescending { it.publishedAt }.forEach { a -> ArticleLine(a, bubbles) { openUrl(ctx, a.url) } }
        Text("KI-generiert – Quellen prüfen.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 16.dp))
    }
}

@Composable
private fun VersionMenu(d: DossierDetail, onPick: (Int) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { open = true }) { Text("Verlauf (${d.versions.size})") }
        DropdownMenu(open, { open = false }) {
            d.versions.forEach { vi ->
                DropdownMenuItem(
                    text = {
                        Column {
                            Text("Stand ${vi.version} · ${absoluteTime(vi.createdAt)}")
                            Text("${vi.newArticleCount} Artikel · ${modelName(vi.model)}" + (vi.costEur?.let { " · ${euro(it, 3)}" } ?: "") + if (vi.trigger == "manual") " · manuell" else "",
                                style = MaterialTheme.typography.labelSmall)
                        }
                    },
                    onClick = { open = false; onPick(vi.version) },
                )
            }
        }
    }
}

/** „Jetzt aktualisieren“: Kostenangebot je Modell (kostenlos), dann Start; während des Laufs Live-Fortschritt. */
@Composable
private fun UpdatePanel(vm: AppViewModel, d: DossierDetail, progress: net.jandev.parallax.data.LlmProgress?) {
    val preview by vm.dossierPreview.collectAsStateWithLifecycle()
    if (d.lastUpdateStatus == "running") {
        Spacer(Modifier.height(8.dp))
        AnalysisProgress(progress)
        Text("Das Dossier wird fortgeschrieben – du kannst die Seite verlassen.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        return
    }
    dossierStatus(d.lastUpdateStatus, d.lastUpdateDetail)?.let {
        Text(it, style = MaterialTheme.typography.bodySmall, color = if (d.lastUpdateStatus == "no_news") MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 6.dp))
    }
    if (d.lastUpdateStatus == "blocked" && isBudgetBlock(d.lastUpdateDetail)) OverBudgetButton("Trotz Budget aktualisieren") { vm.startDossierUpdate("", true) }
    when (val p = preview) {
        null -> OutlinedButton(onClick = { vm.loadDossierPreview() }, modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
            Text(if (d.current == null) "Ersten Stand erstellen …" else "Jetzt aktualisieren …")
        }
        Load.Loading -> Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp); Spacer(Modifier.width(8.dp)); Text("Kosten werden berechnet …")
        }
        is Load.Err -> Text(p.message, color = MaterialTheme.colorScheme.error)
        is Load.Ok -> Card(Modifier.fillMaxWidth().padding(top = 8.dp)) {
            Column(Modifier.padding(12.dp)) {
                val pv = p.value
                if (pv.selectedArticles == 0) {
                    Text("Keine neuen Artikel seit dem letzten Stand – ein Update brächte nichts Neues.", style = MaterialTheme.typography.bodyMedium)
                    TextButton(onClick = { vm.hideDossierPreview() }) { Text("Schließen") }
                    return@Column
                }
                Text(
                    "${pv.newArticles} neue Artikel" + (pv.since?.let { " seit ${absoluteTime(it)}" } ?: "") +
                        if (pv.selectedArticles < pv.newArticles) ", davon ${pv.selectedArticles} ausgewogen nach Bubbles ausgewählt" else "",
                    style = MaterialTheme.typography.bodyMedium,
                )
                var selected by rememberSaveable { mutableStateOf(pv.defaultModel) }
                ModelQuotePicker(pv.quotes, selected, pv.defaultModel) { selected = it }
                StartAnalysisButton(pv.quotes.firstOrNull { it.model == selected }, pv.apiKeyConfigured, busy = false) { override ->
                    vm.startDossierUpdate(selected, override)
                    vm.hideDossierPreview()
                }
                TextButton(onClick = { vm.hideDossierPreview() }) { Text("Abbrechen") }
            }
        }
    }
}

@Composable
private fun Bullet(text: String, el: JsonElement, arts: Map<Long, TopicArticle>, isNew: Boolean = false, open: (String) -> Unit) {
    Row(Modifier.padding(vertical = 4.dp)) {
        Text("–", Modifier.width(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Column {
            Row(verticalAlignment = Alignment.Top) {
                if (isNew) { NewTag(); Spacer(Modifier.width(6.dp)) }
                Text(text, style = MaterialTheme.typography.bodyMedium)
            }
            SourceLinks(el, arts, open)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SourceLinks(el: JsonElement, arts: Map<Long, TopicArticle>, open: (String) -> Unit) {
    val list = el.ids().mapNotNull { arts[it] }.distinctBy { it.sourceName }
    if (list.isEmpty()) return
    FlowRow(Modifier.padding(top = 2.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        list.take(5).forEach { a ->
            Text(a.sourceName, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.secondary, maxLines = 1,
                textDecoration = TextDecoration.Underline, modifier = Modifier.clickable { open(a.url) })
        }
    }
}

@Composable
private fun ArticleLine(a: TopicArticle, bubbles: List<Bubble>, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 6.dp)) {
        Text("${a.sourceName} · ${relativeTime(a.publishedAt)}", style = MaterialTheme.typography.labelMedium,
            color = bubbles.firstOrNull { it.id == a.bubbleId }?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.onSurfaceVariant)
        Text(a.title, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun TimelineTab(d: DossierDetail) {
    val ctx = LocalContext.current
    val arts = d.articles.associateBy { it.id }
    val events = d.current?.timeline.orEmpty().reversed()
    if (events.isEmpty()) {
        Text("Noch keine Ereignisse – die Zeitachse entsteht mit dem ersten Stand.", Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        return
    }
    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        items(events) { e ->
            Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min).padding(vertical = 2.dp)) {
                Text(e.str("date") ?: "", style = MaterialTheme.typography.labelMedium, modifier = Modifier.width(84.dp).padding(top = 8.dp))
                Box(Modifier.width(14.dp).fillMaxHeight()) {
                    Box(Modifier.width(2.dp).fillMaxHeight().align(Alignment.TopCenter).background(MaterialTheme.colorScheme.outlineVariant))
                    Box(Modifier.padding(top = 10.dp).size(8.dp).align(Alignment.TopCenter)
                        .background(if (e.isNew()) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline, CircleShape))
                }
                Column(Modifier.weight(1f).padding(start = 8.dp, top = 6.dp, bottom = 6.dp)) {
                    if (e.isNew() && (d.current?.version ?: 1) > 1) NewTag()
                    Text(e.str("event") ?: "", style = MaterialTheme.typography.bodyMedium)
                    SourceLinks(e, arts) { openUrl(ctx, it) }
                }
            }
        }
    }
}

@Composable
private fun TickerTab(vm: AppViewModel, t: AppViewModel.TickerState, bubbles: List<Bubble>, onOpenStory: (Long) -> Unit) {
    val ctx = LocalContext.current
    val list = rememberLazyListState()
    val byId = bubbles.associateBy { it.id }
    // neue Live-Einträge oben: Liste mitnehmen, wenn man ganz oben steht
    LaunchedEffect(t.items.firstOrNull()?.articleId) { if (list.firstVisibleItemIndex <= 1) list.animateScrollToItem(0) }
    LaunchedEffect(list.canScrollForward, t.items.size) { if (!list.canScrollForward && t.next != null) vm.loadTicker(more = true) }
    LazyColumn(Modifier.fillMaxSize(), state = list) {
        item {
            Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                LiveDot(t.live)
                Spacer(Modifier.width(8.dp))
                Text(if (t.live) "Live – neue Artikel erscheinen automatisch" else "Verbinde …", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(t.items, key = { it.articleId }) { item ->
            TickerRow(item, byId[item.bubbleId], item.articleId in t.fresh, onOpenStory) { openUrl(ctx, item.url) }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
        item {
            when {
                t.loading -> Box(Modifier.fillMaxWidth().padding(16.dp)) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
                t.error != null -> Text(t.error, Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error)
                t.items.isEmpty() -> Text("Noch keine passenden Artikel.", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun TickerRow(item: TickerItem, bubble: Bubble?, fresh: Boolean, onOpenStory: (Long) -> Unit, onClick: () -> Unit) {
    val bg by animateColorAsState(if (fresh) MaterialTheme.colorScheme.primaryContainer.copy(alpha = 0.4f) else Color.Transparent, label = "fresh")
    Row(Modifier.fillMaxWidth().background(bg).clickable(onClick = onClick).height(IntrinsicSize.Min).padding(horizontal = 16.dp, vertical = 10.dp)) {
        Box(Modifier.width(3.dp).fillMaxHeight().background(bubble?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${item.sourceName} · ${relativeTime(item.publishedAt ?: item.matchedAt)}", style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
                if (fresh) Text("LIVE", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = Color(0xFFE5484D))
            }
            Text(item.title, style = MaterialTheme.typography.bodyLarge, maxLines = 3, overflow = TextOverflow.Ellipsis)
            item.lead?.let { Text(it, style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(top = 2.dp)) {
                item.reason?.let { Text("Treffer: " + it.replace("+", " · "), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                item.storyId?.let { sid ->
                    Text("Alle Perspektiven", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.secondary,
                        textDecoration = TextDecoration.Underline, modifier = Modifier.clickable { onOpenStory(sid) })
                }
            }
        }
    }
}

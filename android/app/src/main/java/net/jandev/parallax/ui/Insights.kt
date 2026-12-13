package net.jandev.parallax.ui

import kotlinx.coroutines.launch

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import net.jandev.parallax.data.ActorNetwork
import net.jandev.parallax.data.AttentionMap
import net.jandev.parallax.data.InsightBubble
import net.jandev.parallax.data.InsightCell
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.ln
import kotlin.math.sin
import kotlin.math.sqrt

// ---------------- Tab „Einblicke“: Aufmerksamkeit je Bubble ----------------

/** Kurzzeichen einer Bubble für Spaltenköpfe: Initialen („Leitmedien Mitte-links“ → „ML“, „International“ → „IN“). */
fun bubbleAbbrev(name: String): String {
    val initials = name.split(' ', '-', '&').filter { it.isNotBlank() }.map { it.first().uppercaseChar() }
    return when {
        initials.size >= 2 -> initials.takeLast(2).joinToString("")
        else -> name.take(2).uppercase(Locale.GERMAN)
    }
}

/** Zellfarbe: über dem Durchschnitt warm, darunter kühl – bewusst ohne Rot/Grün, damit nichts als „gut/schlecht“ erscheint. */
@Composable
private fun cellColor(c: InsightCell?): Color {
    if (c == null) return MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f)
    val l = (ln(c.index.coerceIn(0.05, 20.0)) / ln(2.0)).toFloat().coerceIn(-2f, 2f)  // log2, gekappt bei ¼× … 4×
    return when {
        abs(l) < 0.15f -> MaterialTheme.colorScheme.surfaceVariant
        l > 0 -> MaterialTheme.colorScheme.tertiary.copy(alpha = 0.18f + 0.62f * (l / 2f))
        else -> Color(0xFF6F8FB0).copy(alpha = 0.18f + 0.62f * (-l / 2f))
    }
}

private fun pct(x: Double): String = String.format(Locale.GERMAN, if (x >= 0.1) "%.0f\u00A0%%" else "%.1f\u00A0%%", x * 100)
private fun factor(x: Double): String = String.format(Locale.GERMAN, if (x >= 9.95) "%.0f×" else "%.1f×", x)

@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun InsightsTab(
    vm: AppViewModel, onOpenGroup: (Long, String) -> Unit, onOpenActor: (String) -> Unit,
    onEgo: (String, Int) -> Unit = { _, _ -> }, onNetworkFull: () -> Unit = {},
) {
    var section by rememberSaveable { mutableStateOf("attention") }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(section == "attention", { section = "attention" }, label = { Text("Aufmerksamkeit") })
            FilterChip(section == "network", { section = "network" }, label = { Text("Netzwerk aller Akteure") })
        }
        if (section == "network") GlobalNetworkView(vm, onOpenActor, onEgo, onFullscreen = onNetworkFull)
        else AttentionTab(vm, onOpenGroup, onOpenActor)
    }
}

@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun AttentionTab(vm: AppViewModel, onOpenGroup: (Long, String) -> Unit, onOpenActor: (String) -> Unit) {
    var view by rememberSaveable { mutableStateOf("topics") }  // topics | persons | names
    var days by rememberSaveable { mutableIntStateOf(7) }
    var category by rememberSaveable { mutableStateOf<String?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    var data by remember { mutableStateOf<AttentionMap?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var selected by remember { mutableStateOf<Pair<String, Int>?>(null) }  // Zeile, Bubble
    LaunchedEffect(view, days, category, reload) {
        loading = true; selected = null
        val r = if (view == "topics") vm.insightTopics(days, category) else vm.insightNames(days, view == "persons")
        r.onSuccess { data = it; error = null }.onFailure { error = it.message }
        loading = false
    }
    PullToRefreshBox(isRefreshing = false, onRefresh = { reload++ }, modifier = Modifier.fillMaxSize()) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
            item {
                Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
                    Text("Wem gibt welche Bubble wie viel Aufmerksamkeit?", style = MaterialTheme.typography.titleMedium)
                    Text("Anteil an der eigenen Berichterstattung im Vergleich zum Durchschnitt aller Bubbles.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(listOf("topics" to "Dachthemen", "persons" to "Personen", "names" to "Alle Namen")) { (k, l) ->
                        FilterChip(view == k, { view = k }, label = { Text(l) })
                    }
                    item { Spacer(Modifier.width(8.dp)) }
                    items(listOf(7, 14, 30)) { d -> FilterChip(days == d, { days = d }, label = { Text("$d Tage") }) }
                }
                val cats = data?.categories.orEmpty()
                if (view == "topics" && cats.isNotEmpty()) {
                    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        item { FilterChip(category == null, { category = null }, label = { Text("Alle Ressorts") }) }
                        items(cats) { c -> FilterChip(category == c, { category = c }, label = { Text(c) }) }
                    }
                }
            }
            val d = data
            when {
                d == null && loading -> item { Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() } }
                d == null -> item {
                    Column(Modifier.padding(16.dp)) {
                        Text(error ?: "Keine Daten", color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { reload++ }) { Text("Erneut versuchen") }
                    }
                }
                else -> {
                    item { HeatmapHeader(d.bubbles, loading) }
                    if (d.rows.isEmpty()) item {
                        Text("Zu wenige Artikel im Zeitraum.", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    items(d.rows, key = { it.label }) { r ->
                        Column {
                            HeatmapRow(
                                r.label, r.total, d.bubbles, r.cells,
                                selectedBubble = selected?.takeIf { it.first == r.label }?.second,
                                onLabel = { if (r.id != null) onOpenGroup(r.id, r.label) else onOpenActor(r.label) },
                                onCell = { b -> selected = if (selected == r.label to b) null else r.label to b },
                            )
                            val sel = selected
                            if (sel != null && sel.first == r.label) {
                                val b = d.bubbles.firstOrNull { it.id == sel.second }
                                val c = r.cells[sel.second.toString()]
                                if (b != null && c != null) CellDetail(b, c, d.bubbleTotals[b.id.toString()] ?: 0, d.kind)
                            }
                        }
                    }
                    item { HeatmapLegend(d.bubbles, d.note) }
                    item { InsightsAiRow(vm) { reload++ } }
                }
            }
        }
    }
}

private val LABEL_W = 124.dp
private val CELL = 30.dp

@Composable
private fun HeatmapHeader(bubbles: List<InsightBubble>, loading: Boolean) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 14.dp, bottom = 4.dp), verticalAlignment = Alignment.Bottom) {
        Box(Modifier.width(LABEL_W)) {
            if (loading) CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
        }
        Row(Modifier.weight(1f)) {
            bubbles.forEach { b ->
                Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                    Box(Modifier.size(8.dp).clip(CircleShape).background(bubbleColor(b.color)))
                    Text(bubbleAbbrev(b.name), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                }
            }
        }
    }
}

@Composable
private fun HeatmapRow(
    label: String, total: Int, bubbles: List<InsightBubble>, cells: Map<String, InsightCell>, selectedBubble: Int?,
    onLabel: () -> Unit, onCell: (Int) -> Unit,
) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 12.dp, top = 2.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.width(LABEL_W).clickable(onClick = onLabel).padding(end = 6.dp)) {
            Text(label, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text("$total Artikel", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Row(Modifier.weight(1f)) {
            bubbles.forEach { b ->
                val c = cells[b.id.toString()]
                val sel = selectedBubble == b.id
                // Zellen teilen sich die Restbreite – passt auch bei großer Systemschrift
                Box(
                    Modifier.weight(1f).height(CELL).padding(1.dp).clip(RoundedCornerShape(4.dp)).background(cellColor(c))
                        .then(if (sel) Modifier.border(2.dp, MaterialTheme.colorScheme.onSurface, RoundedCornerShape(4.dp)) else Modifier)
                        .clickable { onCell(b.id) },
                    contentAlignment = Alignment.Center,
                ) {
                    if (c != null) Text(
                        if (c.n == 0) "–" else String.format(Locale.GERMAN, if (c.index >= 9.95) "%.0f" else "%.1f", c.index),
                        style = TextStyle(fontSize = 10.sp), color = MaterialTheme.colorScheme.onSurface, maxLines = 1,
                    )
                }
            }
        }
    }
}

@Composable
private fun CellDetail(b: InsightBubble, c: InsightCell, bubbleTotal: Int, kind: String) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp)
            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f), RoundedCornerShape(8.dp)).padding(10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(bubbleColor(b.color)))
        Spacer(Modifier.width(8.dp))
        val basis = if (kind == "topics") "eingeordneten Artikeln" else "Artikeln"
        Text(
            "${b.name}: ${c.n} von $bubbleTotal $basis (${pct(c.share)}) · ${factor(c.index)} der durchschnittlichen Aufmerksamkeit",
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun HeatmapLegend(bubbles: List<InsightBubble>, note: String?) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("weniger", style = MaterialTheme.typography.labelSmall, color = muted)
            Spacer(Modifier.width(6.dp))
            listOf(0.25, 0.5, 1.0, 2.0, 4.0).forEach { x ->
                Box(Modifier.size(width = 22.dp, height = 12.dp).padding(horizontal = 1.dp).background(cellColor(InsightCell(n = 1, index = x))))
            }
            Spacer(Modifier.width(6.dp))
            Text("mehr als Ø", style = MaterialTheme.typography.labelSmall, color = muted)
        }
        Text("Zahl = Vielfaches des Durchschnitts (1,0 = wie Ø). Zelle antippen für Details, Namen antippen zum Öffnen.",
            style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 6.dp))
        FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            bubbles.forEach { b ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(bubbleAbbrev(b.name), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.width(4.dp))
                    Box(Modifier.size(8.dp).clip(CircleShape).background(bubbleColor(b.color)))
                    Spacer(Modifier.width(4.dp))
                    Text(b.name, style = MaterialTheme.typography.labelSmall, color = muted)
                }
            }
        }
        note?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 10.dp)) }
    }
}


/** Schalter „Namen per KI aufbereiten“ (vereinheitlichen, einordnen, Bruchstücke aussortieren) mit Stand und Sofortlauf. */
@Composable
private fun InsightsAiRow(vm: AppViewModel, onChanged: () -> Unit) {
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var cfg by remember { mutableStateOf<net.jandev.parallax.data.InsightsAiSettings?>(null) }
    var msg by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { vm.insightsAi().onSuccess { cfg = it } }
    val c = cfg ?: return
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Namen per KI aufbereiten", style = MaterialTheme.typography.bodyMedium)
                Text("Schreibweisen vereinheitlichen, Personen/Parteien/Orte einordnen, Bruchstücke aussortieren. " +
                    "Täglich für neue Namen, wenige Cent im Monat.", style = MaterialTheme.typography.labelSmall, color = muted)
            }
            androidx.compose.material3.Switch(c.enabled, { on ->
                scope.launch { vm.setInsightsAi(on).onSuccess { cfg = it; onChanged() } }
            })
        }
        Text(
            "${c.namesAi} Namen aufbereitet · ${c.namesTyped} mit Typ aus der Namenserkennung" +
                (c.lastRunAt?.let { " · zuletzt ${relativeTime(it)}" } ?: "") + (c.lastStatus?.let { ": $it" } ?: ""),
            style = MaterialTheme.typography.labelSmall, color = muted,
        )
        if (c.enabled) TextButton(onClick = {
            scope.launch { vm.runNormalize().onSuccess { msg = "Läuft im Hintergrund – in einigen Minuten neu laden." }.onFailure { msg = it.message } }
        }) { Text("Neue Namen jetzt aufbereiten") }
        msg?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = muted) }
    }
}

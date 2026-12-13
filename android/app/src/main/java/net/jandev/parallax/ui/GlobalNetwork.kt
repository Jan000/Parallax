package net.jandev.parallax.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import net.jandev.parallax.data.ActorNetwork
import net.jandev.parallax.data.ActorSuggestion
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.GlobalNetRaw
import net.jandev.parallax.data.NetworkNode
import net.jandev.parallax.data.toNetwork
import java.text.Normalizer
import java.util.Locale

// ---------------- Gesamtnetz aller Akteure (Einblicke → Netzwerk) ----------------

private const val GLOBAL_BASE_VISIBLE = 40   // Namen in der Startansicht; mit dem Zoom quadratisch mehr
private const val GLOBAL_MAX_SCALE = 60f      // tief genug, um auch seltene Namen zu erreichen

/** Arten für Filter und Färbung; „other“ umfasst Ereignis, Sonstiges und Unbekanntes. */
private val KINDS = listOf("person" to "Personen", "party" to "Parteien", "organization" to "Organisationen", "place" to "Orte", "other" to "Sonstige")
private fun kindKey(k: String?) = when (k) { "person", "party", "organization", "place" -> k; else -> "other" }
private val KIND_COLORS = mapOf(
    "person" to Color(0xFFD9A35B), "party" to Color(0xFF6F9BC4), "organization" to Color(0xFF8DB38B),
    "place" to Color(0xFFB58BC4), "other" to Color(0xFF8A9099),
)
private val NO_FOCUS = Color(0xFF5C636B)
private val KIND_SINGULAR = mapOf("person" to "Person", "party" to "Partei", "organization" to "Organisation", "place" to "Ort", "other" to null)

private fun fold(s: String): String =
    Normalizer.normalize(s.lowercase(Locale.GERMAN), Normalizer.Form.NFD).replace(Regex("\\p{M}+"), "").replace('-', ' ')

/**
 * Netzwerk aller Akteure eines Zeitraums: Suche mit Vorschlägen, Filter (Art, Gruppe, Linien, Zeitraum),
 * Färbung nach Gruppe, Art oder Bubble-Schwerpunkt. [onFullscreen] = Vollbild öffnen (null im Vollbild selbst).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun GlobalNetworkView(
    vm: AppViewModel,
    onOpenActor: (String) -> Unit,
    onEgo: (String, Int) -> Unit,
    onFullscreen: (() -> Unit)?,
) {
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    var days by rememberSaveable { mutableIntStateOf(7) }
    var raw by remember(days) { mutableStateOf<GlobalNetRaw?>(null) }
    var full by remember(days) { mutableStateOf<ActorNetwork?>(null) }
    var error by remember(days) { mutableStateOf<String?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    LaunchedEffect(days, reload) {
        error = null
        while (true) {
            val r = vm.globalNetwork(days, force = reload > 0)
            r.onFailure { error = it.message }
            val v = r.getOrNull() ?: break
            if (v.status == "building") { raw = v; delay(15_000); continue }  // Server rechnet noch
            raw = v
            full = withContext(Dispatchers.Default) { v.toNetwork() }
            break
        }
    }
    var colorMode by rememberSaveable { mutableStateOf("group") }
    var kinds by rememberSaveable { mutableStateOf(KINDS.map { it.first }.toSet()) }
    var groupFilter by rememberSaveable { mutableStateOf<Int?>(null) }
    var level by rememberSaveable { mutableIntStateOf(1) }
    var query by rememberSaveable { mutableStateOf("") }
    var selected by remember(days) { mutableStateOf<String?>(null) }
    var filtersOpen by rememberSaveable { mutableStateOf(false) }
    var info by remember { mutableStateOf(false) }
    var edgeCount by remember { mutableIntStateOf(0) }
    val zoom = remember(days, kinds, groupFilter) { NetworkZoom(GLOBAL_BASE_VISIBLE, GLOBAL_MAX_SCALE) }
    val focus = LocalFocusManager.current
    val muted = MaterialTheme.colorScheme.onSurfaceVariant

    // Filter anwenden und neu ranken (damit die Dichte beim Zoomen gleich bleibt)
    val net = remember(full, kinds, groupFilter) {
        val f = full ?: return@remember null
        if (kinds.size == KINDS.size && groupFilter == null) return@remember f
        val keep = f.nodes.filter { kindKey(it.kind) in kinds && (groupFilter == null || it.community == groupFilter) }
            .mapIndexed { i, n -> n.copy(rank = i + 1) }
        val names = keep.mapTo(HashSet()) { it.name }
        f.copy(nodes = keep, edges = f.edges.filter { it.a in names && it.b in names })
    }
    val byName = remember(net) { net?.nodes?.associateBy { it.name }.orEmpty() }
    val bubbleById = bubbles.associateBy { it.id }
    // Schwerpunkt-Farbe je Name einmal vorberechnen (nicht je Bild suchen)
    val focusColor = remember(raw, bubbles) {
        raw?.nodes?.associate { gn -> gn.name to (gn.focus?.let { id -> bubbleById[id]?.let { bubbleColor(it.color) } } ?: NO_FOCUS) }.orEmpty()
    }
    val colorOf: (NetworkNode) -> Color = when (colorMode) {
        "kind" -> { n -> KIND_COLORS[kindKey(n.kind)] ?: NO_FOCUS }
        "focus" -> { n -> focusColor[n.name] ?: NO_FOCUS }
        else -> { n -> groupColor(n.community, NO_FOCUS) }
    }

    Column(Modifier.fillMaxSize()) {
        // Suche + Filter + Vollbild
        Row(Modifier.padding(horizontal = 12.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = query, onValueChange = { query = it }, singleLine = true,
                placeholder = { Text("Name suchen", maxLines = 1) },
                textStyle = MaterialTheme.typography.bodyMedium,
                leadingIcon = { Icon(Icons.Filled.Search, null) },
                trailingIcon = { if (query.isNotEmpty()) IconButton(onClick = { query = "" }) { Icon(Icons.Filled.Close, "Leeren") } },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
                modifier = Modifier.weight(1f),
            )
            IconButton(onClick = { filtersOpen = !filtersOpen }) {
                Box {
                    Icon(Icons.Filled.Menu, "Filter")
                    val active = (kinds.size < KINDS.size) || groupFilter != null || days != 7 || colorMode != "group"
                    if (active) Box(Modifier.size(8.dp).clip(CircleShape).background(MaterialTheme.colorScheme.tertiary).align(Alignment.TopEnd))
                }
            }
            IconButton(onClick = { info = true }) { Icon(Icons.Filled.Info, "Erklärung") }
            if (onFullscreen != null) IconButton(onClick = onFullscreen) { Text("⤢", style = MaterialTheme.typography.titleLarge) }
        }
        if (filtersOpen) FilterPanel(
            days = days, onDays = { days = it; selected = null },
            colorMode = colorMode, onColor = { colorMode = it },
            kinds = kinds, onKinds = { kinds = it; selected = null },
            level = level, onLevel = { level = it },
        )
        val r = raw
        val n = net
        if (n == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                when {
                    error != null -> Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(error ?: "", color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { reload++ }) { Text("Erneut versuchen") }
                    }
                    r?.status == "building" -> Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(24.dp)) {
                        CircularProgressIndicator()
                        Text("Das Netz wird gerade berechnet (etwa 1–2 Minuten) …", style = MaterialTheme.typography.bodySmall, color = muted,
                            modifier = Modifier.padding(top = 8.dp))
                    }
                    else -> CircularProgressIndicator()
                }
            }
            return@Column
        }
        // Kopfzeile und Legende
        Text(
            "%,d Namen · %,d Verbindungen · %d Gruppen · %d Tage".format(Locale.GERMAN, n.nodes.size, n.edges.size, r?.groups ?: 0, days) +
                (r?.builtAt?.let { " · Stand ${relativeTime(it)}" } ?: ""),
            style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(horizontal = 16.dp),
        )
        Legend(colorMode, full ?: n, bubbles, groupFilter) { g -> groupFilter = if (groupFilter == g) null else g; selected = null }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            NetworkGraph(
                n, zoom, Modifier.fillMaxSize(), selected = selected, onSelect = { selected = it; focus.clearFocus() },
                strictness = listOf(0.7f, 0.3f, 0f)[level], onEdgeCount = { if (it != edgeCount) edgeCount = it }, nodeColor = colorOf,
                nodeSize = 0.7f, growWithZoom = false,
            )
            Text(
                "${visibleNodeCount(zoom.relative, n.nodes.size, GLOBAL_BASE_VISIBLE)} von %,d sichtbar · $edgeCount Linien".format(Locale.GERMAN, n.nodes.size),
                style = MaterialTheme.typography.labelSmall, color = muted,
                modifier = Modifier.align(Alignment.BottomStart).padding(12.dp)
                    .background(MaterialTheme.colorScheme.background.copy(alpha = 0.8f), RoundedCornerShape(6.dp)).padding(horizontal = 6.dp, vertical = 2.dp),
            )
            Column(Modifier.align(Alignment.BottomEnd).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                SmallRoundButton("+") { zoom.zoomBy(1.8f) }
                SmallRoundButton("−") { zoom.zoomBy(1 / 1.8f) }
                SmallRoundButton("⤢") { zoom.reset(); selected = null }
            }
            // Vorschläge beim Tippen: Namen im Netz (sofort) und weitere vom Server
            if (query.trim().length >= 2) Suggestions(vm, query.trim(), n, onPick = { name ->
                query = ""; focus.clearFocus()
                byName[name]?.let { node -> selected = name; zoom.focus(node.x, node.y, node.rank) }
            }, onOutside = { name -> query = ""; focus.clearFocus(); onOpenActor(name) })
        }
        selected?.let { sel ->
            val node = byName[sel]
            val rawNode = r?.nodes?.firstOrNull { it.name == sel }
            if (node != null) GlobalNodeDetail(
                n, node, rawNode?.b.orEmpty(), r?.bubbleIds.orEmpty(), r?.bubbleTotals.orEmpty(), rawNode?.focus, bubbles,
                onClose = { selected = null },
                onSelect = { name -> byName[name]?.let { selected = name; zoom.focus(it.x, it.y, it.rank) } },
                onProfile = { onOpenActor(sel) }, onEgo = { onEgo(sel, days) },
            )
        }
    }
    if (info) AlertDialog(
        onDismissRequest = { info = false },
        confirmButton = { TextButton(onClick = { info = false }) { Text("Schließen") } },
        title = { Text("Netzwerk aller Akteure") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Alle vereinheitlichten Namen, die im Zeitraum in mindestens 3 Artikeln vorkommen (Bruchstücke, Rollen und Mediennamen ausgenommen). " +
                    "Linie = beide Namen stehen deutlich öfter im selben Artikel, als bei Zufall zu erwarten.", style = MaterialTheme.typography.bodySmall)
                Text("• Größe = Zahl der Artikel · Form = Person ●, Partei/Organisation ■, Ort ◆\n" +
                    "• Farbe wählbar: Gruppe (automatisch erkannte, eng verknüpfte Namen), Art oder Bubble-Schwerpunkt " +
                    "(Bubble, die den Namen deutlich häufiger nennt als der Durchschnitt aller Bubbles – beschreibt Aufmerksamkeit, keine Wertung)\n" +
                    "• Hineinzoomen zeigt seltenere Namen; Suche springt zu jedem Namen\n" +
                    "• Antippen zeigt Bubble-Profil und stärkste Verbindungen; „Netzwerk“ öffnet das eigene Netz des Namens (Nennung im selben Satz)",
                    style = MaterialTheme.typography.bodySmall)
                Text("Wird alle 2 Stunden neu berechnet, ohne KI-Kosten.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        },
    )
}

@Composable
private fun SmallRoundButton(symbol: String, onClick: () -> Unit) {
    Surface(onClick = onClick, shape = CircleShape, color = MaterialTheme.colorScheme.surfaceContainerHigh, shadowElevation = 2.dp,
        modifier = Modifier.size(38.dp)) {
        Box(contentAlignment = Alignment.Center) { Text(symbol, style = MaterialTheme.typography.titleMedium) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun FilterPanel(
    days: Int, onDays: (Int) -> Unit, colorMode: String, onColor: (String) -> Unit,
    kinds: Set<String>, onKinds: (Set<String>) -> Unit, level: Int, onLevel: (Int) -> Unit,
) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(12.dp))
        .padding(horizontal = 10.dp, vertical = 6.dp)) {
        @Composable fun Label(t: String) = Text(t, style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 4.dp))
        Label("Zeitraum")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf(7, 30).forEach { d -> FilterChip(days == d, { onDays(d) }, label = { Text("$d Tage") }) }
        }
        Label("Farbe nach")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("group" to "Gruppe", "kind" to "Art", "focus" to "Bubble-Schwerpunkt").forEach { (k, l) -> FilterChip(colorMode == k, { onColor(k) }, label = { Text(l) }) }
        }
        Label("Arten")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            KINDS.forEach { (k, l) ->
                FilterChip(k in kinds, { onKinds(if (k in kinds) (kinds - k).ifEmpty { kinds } else kinds + k) }, label = { Text(l) })
            }
        }
        Label("Linien")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("Starke", "Mittel", "Alle").forEachIndexed { i, l -> FilterChip(level == i, { onLevel(i) }, label = { Text(l) }) }
        }
    }
}

/** Legende passend zur Färbung; bei Gruppen antippbar (filtert auf die Gruppe). */
@Composable
private fun Legend(colorMode: String, net: ActorNetwork, bubbles: List<Bubble>, groupFilter: Int?, onGroup: (Int) -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val entries: List<Triple<Color, String, Int?>> = when (colorMode) {
        "kind" -> KINDS.map { (k, l) -> Triple(KIND_COLORS[k] ?: NO_FOCUS, l, null) }
        "focus" -> bubbles.map { Triple(bubbleColor(it.color), it.name, null) } + Triple(NO_FOCUS, "ohne Schwerpunkt", null)
        else -> net.nodes.filter { it.community >= 0 }.groupBy { it.community }.entries
            .sortedBy { it.key }.take(12)
            .map { (g, m) -> Triple(groupColor(g, NO_FOCUS), m.sortedBy { it.rank }.take(2).joinToString(", ") { it.name }, g) }
    }
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(vertical = 2.dp)) {
        items(entries) { (col, label, g) ->
            val active = g != null && groupFilter == g
            Row(verticalAlignment = Alignment.CenterVertically,
                modifier = (if (g != null) Modifier.clickable { onGroup(g) } else Modifier).padding(vertical = 4.dp)) {
                Box(Modifier.size(9.dp).clip(CircleShape).background(col))
                Spacer(Modifier.width(4.dp))
                Text(if (active) "$label ✕" else label, style = MaterialTheme.typography.labelMedium,
                    color = if (active) MaterialTheme.colorScheme.onSurface else muted, maxLines = 1)
            }
        }
    }
}

/** Vorschläge: Namen im Netz (enthält die Eingabe, Wortanfang zuerst, nach Häufigkeit) und weitere vom Server. */
@Composable
private fun Suggestions(vm: AppViewModel, query: String, net: ActorNetwork, onPick: (String) -> Unit, onOutside: (String) -> Unit) {
    val q = fold(query)
    val local = remember(net, q) {
        net.nodes.asSequence().filter { fold(it.name).contains(q) }
            .sortedWith(compareBy({ !fold(it.name).split(' ').any { w -> w.startsWith(q) } }, { it.rank }))
            .take(7).toList()
    }
    var remote by remember(q) { mutableStateOf<List<ActorSuggestion>>(emptyList()) }
    LaunchedEffect(q, local.isEmpty()) {
        remote = emptyList()
        // Server-Suche nur, wenn das Netz keinen Treffer hat (seltene Namen; sonst eher Satzbruchstücke)
        if (q.length < 3 || local.isNotEmpty()) return@LaunchedEffect
        delay(300)
        vm.actorSuggest(query).onSuccess { list ->
            val have = net.nodes.mapTo(HashSet()) { fold(it.name) }
            remote = list.filter { a ->
                val f = fold(a.name)
                f !in have && !a.name.contains(':') && have.none { it.endsWith(" $f") }
            }.take(4)
        }
    }
    Surface(shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh, shadowElevation = 6.dp,
        modifier = Modifier.padding(horizontal = 12.dp).fillMaxWidth().heightIn(max = 320.dp)) {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            if (local.isEmpty() && remote.isEmpty()) Text("Kein Treffer im Netz", Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall)
            local.forEach { n ->
                Row(Modifier.fillMaxWidth().clickable { onPick(n.name) }.padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(9.dp).clip(CircleShape).background(KIND_COLORS[kindKey(n.kind)] ?: NO_FOCUS))
                    Spacer(Modifier.width(8.dp))
                    Text(n.name, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text("${n.count}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            remote.forEach { a ->
                Row(Modifier.fillMaxWidth().clickable { onOutside(a.name) }.padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(a.name, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1)
                    Text("Profil öffnen", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                }
            }
        }
    }
}

/** Details zu einem Namen im Gesamtnetz: Art, Bubble-Profil (‰ der Artikel je Bubble) und stärkste Verbindungen. */
@Composable
private fun GlobalNodeDetail(
    net: ActorNetwork, node: NetworkNode, perBubble: List<Int>, bubbleIds: List<Int>, bubbleTotals: List<Int>, focusId: Int?,
    bubbles: List<Bubble>, onClose: () -> Unit, onSelect: (String) -> Unit, onProfile: () -> Unit, onEgo: () -> Unit,
) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val links = remember(net, node.name) {
        net.edges.filter { it.a == node.name || it.b == node.name }.map { (if (it.a == node.name) it.b else it.a) to it }
            .sortedByDescending { it.second.strength }
    }
    val bubbleById = bubbles.associateBy { it.id }
    Column(
        Modifier.fillMaxWidth().heightIn(max = 250.dp).background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp))
            .verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(node.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            TextButton(onClick = onProfile) { Text("Profil") }
            TextButton(onClick = onEgo) { Text("Netzwerk") }
            IconButton(onClick = onClose) { Icon(Icons.Filled.Close, "Schließen") }
        }
        Text(listOfNotNull(KIND_SINGULAR[kindKey(node.kind)], "in ${node.count} Artikeln", "Rang ${node.rank}").joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = muted)
        // Bubble-Profil: Artikel mit dem Namen je 1.000 Artikel der Bubble
        val rates = bubbleIds.indices.mapNotNull { i ->
            val total = bubbleTotals.getOrNull(i) ?: 0
            val b = bubbleById[bubbleIds[i]] ?: return@mapNotNull null
            if (total == 0) null else Triple(b, 1000.0 * (perBubble.getOrNull(i) ?: 0) / total, perBubble.getOrNull(i) ?: 0)
        }
        if (rates.isNotEmpty()) {
            Text("Nennungen je Bubble (‰ ihrer Artikel)", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp, bottom = 2.dp))
            val maxR = rates.maxOf { it.second }.coerceAtLeast(0.01)
            rates.forEach { (b, rate, cnt) ->
                Row(Modifier.fillMaxWidth().padding(vertical = 1.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(b.name, style = MaterialTheme.typography.labelSmall, modifier = Modifier.width(120.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Box(Modifier.weight(1f).height(8.dp)) {
                        Box(Modifier.fillMaxWidth((rate / maxR).toFloat().coerceIn(0f, 1f)).fillMaxHeight().clip(RoundedCornerShape(3.dp)).background(bubbleColor(b.color)))
                    }
                    Text(String.format(Locale.GERMAN, "%.1f ‰", rate) + if (b.id == focusId) " ★" else "", style = MaterialTheme.typography.labelSmall,
                        color = muted, modifier = Modifier.width(64.dp).padding(start = 6.dp), maxLines = 1)
                }
            }
            if (focusId != null) Text("★ Schwerpunkt: nennt den Namen deutlich häufiger als der Durchschnitt der Bubbles (Aufmerksamkeit, keine Wertung).",
                style = MaterialTheme.typography.labelSmall, color = muted)
        }
        if (links.isNotEmpty()) {
            Text("Stärkste Verbindungen (${links.size})", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp, bottom = 2.dp))
            links.take(15).forEach { (other, e) ->
                Row(Modifier.fillMaxWidth().clickable { onSelect(other) }.padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(other, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text("${e.weight} gem. · " + String.format(Locale.GERMAN, "%.1f×", e.lift), style = MaterialTheme.typography.labelSmall, color = muted)
                }
            }
        } else Text("Keine auffällige Verbindung im Zeitraum.", style = MaterialTheme.typography.bodySmall, color = muted, modifier = Modifier.padding(top = 6.dp))
    }
}

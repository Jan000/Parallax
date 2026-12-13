package net.jandev.parallax.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import net.jandev.parallax.data.ActorNetwork
import java.util.Locale
import kotlin.math.hypot
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** Zoomzustand des Netzwerks: Maßstab und Verschiebung in Pixeln. */
class NetworkZoom {
    var scale by mutableFloatStateOf(1f)
    var offset by mutableStateOf(Offset.Zero)
    /** Maßstab der Startansicht (passt die wichtigsten Knoten ein); Detailstufen beziehen sich darauf. */
    var fitScale by mutableFloatStateOf(1f)
    var fitted by mutableStateOf(false)
    val relative get() = scale / fitScale
    fun reset() { fitted = false }
}

private const val BASE_VISIBLE = 14  // Knoten bei Maßstab 1; mit dem Zoom wächst die Zahl quadratisch (gleiche Dichte auf dem Schirm)
private const val MIN_SCALE = 0.6f
private const val MAX_SCALE = 14f

/** Zahl der sichtbaren Knoten beim Maßstab [scale]: Beim Hineinzoomen erscheinen weniger relevante Knoten. */
fun visibleNodeCount(scale: Float, total: Int): Int = (BASE_VISIBLE * scale.coerceAtLeast(1f).pow(2)).roundToInt().coerceIn(BASE_VISIBLE.coerceAtMost(total), total)

/**
 * Netzwerk der Ko-Nennungen. Positionen kommen vom Server (Kräfte-Layout: verbundene Namen liegen beieinander,
 * häufig Mitgenannte näher an der Mitte). Detailstufen: Je weiter hineingezoomt, desto mehr Knoten, Kanten und
 * Beschriftungen; Beschriftungen, die sich überlappen würden, entfallen (wichtigere zuerst).
 * [interactive] = Zoom/Verschieben per Gesten und Antippen zum Auswählen; sonst nur [onTapAnywhere].
 */
@Composable
fun NetworkGraph(
    net: ActorNetwork,
    zoom: NetworkZoom,
    modifier: Modifier = Modifier,
    interactive: Boolean = true,
    selected: String? = null,
    onSelect: (String?) -> Unit = {},
    onTapAnywhere: () -> Unit = {},
    /** 0 = alle Verbindungen, 1 = nur die stärksten; Hineinzoomen senkt die Schwelle zusätzlich. */
    strictness: Float = 0.3f,
    onEdgeCount: (Int) -> Unit = {},
) {
    val measurer = rememberTextMeasurer()
    val cs = MaterialTheme.colorScheme
    val personColor = cs.tertiary
    val otherColor = cs.secondary
    val line = cs.onSurfaceVariant
    val highlight = cs.primary
    val bg = cs.background
    val maxCount = net.nodes.maxOfOrNull { it.count }?.coerceAtLeast(1) ?: 1
    val byName = remember(net) { net.nodes.associateBy { it.name } }
    val neighbors = remember(net, selected) {
        if (selected == null) emptySet() else net.edges.filter { it.a == selected || it.b == selected }.flatMap { listOf(it.a, it.b) }.toSet()
    }
    // zuletzt gezeichnete Bildschirmpositionen der sichtbaren Knoten (für das Antippen)
    var hitPositions by remember(net) { mutableStateOf<Map<String, Offset>>(emptyMap()) }

    var mod = modifier
    if (interactive) {
        mod = mod
            .pointerInput(net) {
                detectTransformGestures { centroid, pan, gestureZoom, _ ->
                    val old = zoom.scale
                    val new = (old * gestureZoom).coerceIn(MIN_SCALE * zoom.fitScale, MAX_SCALE * zoom.fitScale)
                    val c = Offset(size.width / 2f, size.height / 2f)
                    // um den Fingermittelpunkt zoomen
                    zoom.offset = (zoom.offset - (centroid - c)) * (new / old) + (centroid - c) + pan
                    zoom.scale = new
                }
            }
            .pointerInput(net) {
                detectTapGestures(
                    onTap = { p ->
                        val hit = hitPositions.minByOrNull { (_, o) -> hypot(o.x - p.x, o.y - p.y) }
                        onSelect(if (hit != null && hypot(hit.value.x - p.x, hit.value.y - p.y) < 28.dp.toPx()) hit.key else null)
                    },
                    onDoubleTap = { p ->
                        val old = zoom.scale
                        val new = (old * 2f).coerceAtMost(MAX_SCALE * zoom.fitScale)
                        val c = Offset(size.width / 2f, size.height / 2f)
                        zoom.offset = (zoom.offset - (p - c)) * (new / old) + (p - c)
                        zoom.scale = new
                    },
                )
            }
    } else {
        mod = mod.pointerInput(net) { detectTapGestures { onTapAnywhere() } }
    }

    Canvas(mod.clipToBounds()) {
        val base = minOf(size.width, size.height) / 2f
        if (!zoom.fitted && size.width > 0f) {
            // Startansicht: die wichtigsten Knoten samt Mitte formatfüllend einpassen (rechts Platz für Beschriftungen)
            val top = net.nodes.filter { it.rank <= BASE_VISIBLE }
            val xs = top.map { it.x } + 0.0
            val ys = top.map { it.y } + 0.0
            val padX = 40.dp.toPx(); val padR = 110.dp.toPx(); val padY = 36.dp.toPx()
            val spanX = ((xs.max() - xs.min()) * base).toFloat().coerceAtLeast(1f)
            val spanY = ((ys.max() - ys.min()) * base).toFloat().coerceAtLeast(1f)
            val fs = minOf((size.width - padX - padR) / spanX, (size.height - 2 * padY) / spanY).coerceIn(0.3f, 8f)
            val cx = ((xs.max() + xs.min()) / 2 * base * fs).toFloat()
            val cy = ((ys.max() + ys.min()) / 2 * base * fs).toFloat()
            zoom.fitScale = fs; zoom.scale = fs
            zoom.offset = Offset(-cx - (padR - padX) / 2f, -cy)
            zoom.fitted = true
        }
        val c = Offset(size.width / 2f, size.height / 2f) + zoom.offset
        val s = zoom.scale
        val rel = zoom.relative
        fun screen(x: Double, y: Double) = Offset(c.x + (x * base * s).toFloat(), c.y + (y * base * s).toFloat())

        val visibleCount = visibleNodeCount(rel, net.nodes.size)
        val visible = net.nodes.filter { it.rank <= visibleCount || it.name in neighbors || it.name == selected }.map { it.name }.toMutableSet()
        visible.add(net.center)
        val pos = HashMap<String, Offset>(visible.size)
        pos[net.center] = c
        net.nodes.forEach { if (it.name in visible) pos[it.name] = screen(it.x, it.y) }

        // Kanten: keine feste Zahl je Knoten. Gezeigt wird jede (vom Server als überzufällig geprüfte) Verbindung
        // zwischen sichtbaren Knoten, deren Stärke über einer Schwelle liegt: [strictness] wählt das Quantil der
        // Stärken, Hineinzoomen senkt es (je Verdopplung um 0,25). So hat ein Knoten 1, ein anderer 20 Linien.
        // Kanten zur Mitte entfallen – wie eng ein Name mit dem Akteur verbunden ist, zeigt die Kreisgröße.
        val inner = net.edges.filter { it.a != net.center && it.a in pos && it.b in pos }
        val q = (strictness - 0.25f * kotlin.math.log2(rel.coerceAtLeast(1f))).coerceIn(0f, 0.98f)
        val sorted = inner.map { it.strength }.sorted()
        val minStrength = if (sorted.isEmpty() || q <= 0f) 0.0 else sorted[((sorted.size - 1) * q).toInt()]
        val shown = inner.filter { it.strength >= minStrength || (selected != null && (it.a == selected || it.b == selected)) }
        onEdgeCount(shown.size)
        val maxStrength = inner.maxOfOrNull { it.strength }?.coerceAtLeast(0.01) ?: 1.0
        shown.sortedBy { it.strength }.forEach { e ->
            val p1 = pos[e.a] ?: return@forEach
            val p2 = pos[e.b] ?: return@forEach
            val w = (e.strength / maxStrength).toFloat()
            val isSel = selected != null && (e.a == selected || e.b == selected)
            val dim = selected != null && !isSel
            val alpha = when {
                isSel -> 0.15f + 0.8f * w
                dim -> 0.05f
                else -> 0.12f + 0.5f * w
            }
            drawLine(if (isSel) highlight.copy(alpha = alpha) else line.copy(alpha = alpha), p1, p2,
                strokeWidth = ((if (isSel) 1.2f else 0.7f) + 3.5f * w).dp.toPx())
        }

        // Knoten (wichtigste zuletzt, damit sie oben liegen)
        val growth = rel.coerceAtLeast(1f).pow(0.25f)
        val radius = HashMap<String, Float>()
        net.nodes.filter { it.name in visible }.sortedByDescending { it.rank }.forEach { n ->
            val p = pos[n.name] ?: return@forEach
            val r = ((3.5f + 9f * sqrt(n.count.toFloat() / maxCount)) * growth).dp.toPx()
            radius[n.name] = r
            val dim = selected != null && n.name != selected && n.name !in neighbors
            val col = (if (n.person) personColor else otherColor).let { if (dim) it.copy(alpha = 0.25f) else it }
            drawCircle(bg, r + 1.5.dp.toPx(), p)
            drawCircle(col, r, p)
            if (n.name == selected) drawCircle(highlight, r + 4.dp.toPx(), p, style = androidx.compose.ui.graphics.drawscope.Stroke(2.dp.toPx()))
        }
        val cr = (14f * growth).dp.toPx()
        drawCircle(bg, cr + 2.dp.toPx(), c)
        drawCircle(highlight, cr, c)

        // Beschriftungen nach Wichtigkeit; überlappende entfallen. Ausgewählter Knoten und Nachbarn haben Vorrang.
        // Knoten gelten als Hindernisse, damit keine Beschriftung über einem anderen Kreis liegt.
        val obstacles = radius.mapNotNull { (n, r) -> pos[n]?.let { n to Rect(it, r) } } + (net.center to Rect(c, cr))
        val placed = mutableListOf<Rect>()
        fun label(text: String, p: Offset, r: Float, style: TextStyle, force: Boolean = false, owner: String? = null) {
            val m = measurer.measure(text, style)
            val w = m.size.width.toFloat(); val h = m.size.height.toFloat(); val g = 3.dp.toPx()
            // rechts, links, oben, unten – die erste freie Position gewinnt
            val candidates = listOf(
                Offset(p.x + r + g, p.y - h / 2f), Offset(p.x - r - g - w, p.y - h / 2f),
                Offset(p.x - w / 2f, p.y - r - g - h), Offset(p.x - w / 2f, p.y + r + g),
            )
            fun free(rect: Rect) = placed.none { it.overlaps(rect) } && obstacles.none { (n, o) -> n != owner && o.overlaps(rect) } &&
                rect.right <= size.width && rect.left >= 0f && rect.top >= 0f && rect.bottom <= size.height
            val rect = candidates.map { Rect(it, androidx.compose.ui.geometry.Size(w, h)) }.firstOrNull { free(it) }
                ?: if (force) Rect(candidates[0], androidx.compose.ui.geometry.Size(w, h)) else return
            placed += rect
            drawRect(bg.copy(alpha = 0.65f), rect.topLeft, rect.size)
            drawText(m, topLeft = rect.topLeft)
        }
        val centerStyle = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = cs.onSurface)
        label(net.center, c, cr, centerStyle, force = true, owner = net.center)
        val order = net.nodes.filter { it.name in visible }.sortedWith(
            compareBy({ if (it.name == selected) 0 else if (it.name in neighbors) 1 else 2 }, { it.rank }),
        )
        order.forEach { n ->
            val p = pos[n.name] ?: return@forEach
            val dim = selected != null && n.name != selected && n.name !in neighbors
            val size = if (n.rank <= 5 || n.name == selected) 12.sp else 11.sp
            label(
                if (n.name.length > 26) n.name.take(25) + "…" else n.name, p, radius[n.name] ?: 0f,
                TextStyle(fontSize = size, color = cs.onSurface.copy(alpha = if (dim) 0.35f else 1f),
                    fontWeight = if (n.name == selected) FontWeight.SemiBold else FontWeight.Normal),
                force = n.name == selected, owner = n.name,
            )
        }
        hitPositions = pos.filterKeys { it != net.center }
    }
}

@Composable
private fun NetworkLegend(shown: Int, total: Int) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.size(9.dp).clip(CircleShape).background(MaterialTheme.colorScheme.tertiary))
        Text("Person", style = MaterialTheme.typography.labelSmall, color = muted)
        Spacer(Modifier.width(6.dp))
        Box(Modifier.size(9.dp).clip(CircleShape).background(MaterialTheme.colorScheme.secondary))
        Text("Partei, Ort, Organisation …", style = MaterialTheme.typography.labelSmall, color = muted)
        Spacer(Modifier.weight(1f))
        Text("$shown von $total", style = MaterialTheme.typography.labelSmall, color = muted)
    }
}

/** Vorschau auf der Akteursseite (ohne Gesten, damit die Seite scrollbar bleibt); Antippen öffnet die Vollansicht. */
@Composable
fun NetworkPreview(net: ActorNetwork, onExpand: () -> Unit) {
    val zoom = remember(net) { NetworkZoom() }
    Column {
        NetworkGraph(net, zoom, Modifier.fillMaxWidth().heightIn(min = 300.dp, max = 300.dp), interactive = false, onTapAnywhere = onExpand)
        NetworkLegend(visibleNodeCount(zoom.relative, net.nodes.size), net.nodes.size)
        OutlinedButton(onClick = onExpand, modifier = Modifier.padding(top = 6.dp)) { Text("Ganzes Netzwerk erkunden") }
    }
}

/** Vollbild: Pinch-Zoom, Verschieben, Doppeltippen; Antippen wählt einen Knoten und zeigt seine stärksten Verbindungen. */
@Composable
fun NetworkScreen(vm: AppViewModel, name: String, days: Int, onBack: () -> Unit, onOpenActor: (String) -> Unit) {
    var net by remember(name, days) { mutableStateOf<ActorNetwork?>(null) }
    var error by remember(name, days) { mutableStateOf<String?>(null) }
    LaunchedEffect(name, days) { vm.actorInsights(name, days).onSuccess { net = it.network }.onFailure { error = it.message } }
    val zoom = remember { NetworkZoom() }
    var selected by remember { mutableStateOf<String?>(null) }
    var strictness by remember { mutableFloatStateOf(0.3f) }
    var edgeCount by remember { mutableStateOf(0) }
    Scaffold(topBar = {
        SimpleTopBar("Netzwerk · $name", onBack) {
            IconButton(onClick = { zoom.reset(); selected = null }) { Icon(Icons.Filled.Refresh, "Ansicht zurücksetzen") }
        }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            val n = net
            if (n == null) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    if (error != null) Text(error ?: "", color = MaterialTheme.colorScheme.error) else CircularProgressIndicator()
                }
                return@Column
            }
            Column(Modifier.padding(horizontal = 16.dp)) {
                Text("${n.nodes.size} Namen aus ${n.articles} Artikeln der letzten $days Tage. Kreisgröße = wie oft mit ${n.center} genannt, " +
                    "Linie = Stärke der Beziehung untereinander. Zwei Finger zoomen (mehr Namen), ziehen verschiebt, Doppeltippen vergrößert, Antippen wählt aus.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                NetworkLegend(visibleNodeCount(zoom.relative, n.nodes.size), n.nodes.size)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("alle", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    androidx.compose.material3.Slider(strictness, { strictness = it }, Modifier.weight(1f).padding(horizontal = 8.dp), valueRange = 0f..0.95f)
                    Text("nur starke", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text("$edgeCount Verbindungen sichtbar · nur Paare, die deutlich öfter gemeinsam vorkommen als zufällig zu erwarten",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                NetworkGraph(n, zoom, Modifier.fillMaxSize(), selected = selected, onSelect = { selected = it },
                    strictness = strictness, onEdgeCount = { if (it != edgeCount) edgeCount = it })
            }
            selected?.let { sel -> NodeDetail(n, sel, onClose = { selected = null }, onSelect = { selected = it }, onOpen = { onOpenActor(sel) }) }
        }
    }
}

@Composable
private fun NodeDetail(net: ActorNetwork, name: String, onClose: () -> Unit, onSelect: (String) -> Unit, onOpen: () -> Unit) {
    val node = net.nodes.firstOrNull { it.name == name } ?: return
    val links = net.edges.filter { (it.a == name || it.b == name) && it.a != net.center }
        .map { (if (it.a == name) it.b else it.a) to it }.sortedByDescending { it.second.strength }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(
        Modifier.fillMaxWidth().heightIn(max = 260.dp).background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp))
            .verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            IconButton(onClick = onClose) { Icon(Icons.Filled.Close, "Schließen") }
        }
        Text("In ${node.count} von ${net.articles} Artikeln zusammen mit ${net.center} genannt (Rang ${node.rank}).",
            style = MaterialTheme.typography.bodySmall, color = muted)
        if (links.isNotEmpty()) {
            Text("Stärkste Verbindungen im Netz", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp, bottom = 2.dp))
            links.take(8).forEach { (other, e) ->
                Row(Modifier.fillMaxWidth().clickable { onSelect(other) }.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(other, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1)
                    Box(Modifier.width(60.dp).size(width = 60.dp, height = 6.dp).clip(RoundedCornerShape(3.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
                        Box(Modifier.fillMaxSize(e.strength.toFloat().coerceIn(0.03f, 1f)).background(MaterialTheme.colorScheme.primary))
                    }
                    Text("${e.weight} gem." + if (e.lift > 0) String.format(Locale.GERMAN, " · %.1f×", e.lift) else "",
                        style = MaterialTheme.typography.labelSmall, color = muted, maxLines = 1,
                        modifier = Modifier.width(104.dp).padding(start = 6.dp))
                }
            }
            Text("Balken = Stärke (gemeinsame Artikel im Verhältnis dazu, wie oft beide vorkommen); × = so viel häufiger gemeinsam als bei Zufall.",
                style = MaterialTheme.typography.labelSmall, color = muted)
        }
        if (links.isEmpty()) Text(
            "Keine auffällige Einzelbeziehung: Der Name kommt mit vielen anderen etwa so oft vor, wie bei Zufall zu erwarten.",
            style = MaterialTheme.typography.bodySmall, color = muted, modifier = Modifier.padding(top = 6.dp),
        )
        OutlinedButton(onClick = onOpen, modifier = Modifier.padding(top = 6.dp)) { Text("Profil von ${name.take(24)} öffnen") }
    }
}

@Suppress("unused")
private fun pctStr(x: Double) = String.format(Locale.GERMAN, "%.0f %%", x * 100)

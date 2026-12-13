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
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Info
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import net.jandev.parallax.data.ActorNetwork
import net.jandev.parallax.data.ActorRelations
import net.jandev.parallax.data.NetworkNode
import net.jandev.parallax.data.Relation
import java.util.Locale
import kotlin.math.hypot
import kotlinx.coroutines.launch
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** Zoomzustand des Netzwerks: Maßstab und Verschiebung in Pixeln. */
class NetworkZoom(val baseVisible: Int = BASE_VISIBLE, val maxScale: Float = MAX_SCALE) {
    var scale by mutableFloatStateOf(1f)
    var offset by mutableStateOf(Offset.Zero)
    /** Maßstab der Startansicht (passt die wichtigsten Knoten ein); Detailstufen beziehen sich darauf. */
    var fitScale by mutableFloatStateOf(1f)
    var fitted by mutableStateOf(false)
    val relative get() = scale / fitScale
    fun reset() { fitted = false }
    /** Um die Bildschirmmitte zoomen (Knöpfe): der Punkt in der Mitte bleibt stehen. */
    fun zoomBy(f: Float) {
        val new = (scale * f).coerceIn(MIN_SCALE * fitScale, maxScale * fitScale)
        offset *= new / scale
        scale = new
    }
    /** Zuletzt gezeichnete Halbkantenlänge (Layout → Pixel), für [focus]. */
    var base = 1f
    /** Einen Punkt des Layouts in die Mitte holen; mindestens so weit hineinzoomen, dass ein Name vom Rang [rank] sichtbar ist. */
    fun focus(x: Double, y: Double, rank: Int) {
        if (!fitted) return
        val need = fitScale * sqrt(rank.toFloat() / baseVisible).coerceAtLeast(1f) * 1.15f
        scale = maxOf(scale, need).coerceAtMost(maxScale * fitScale)
        offset = Offset(-(x * base * scale).toFloat(), -(y * base * scale).toFloat())
    }
}

private const val BASE_VISIBLE = 14  // Knoten bei Maßstab 1; mit dem Zoom wächst die Zahl quadratisch (gleiche Dichte auf dem Schirm)
private const val MIN_SCALE = 0.6f
private const val MAX_SCALE = 14f

/** Zahl der sichtbaren Knoten beim Maßstab [scale]: Beim Hineinzoomen erscheinen weniger relevante Knoten. */
fun visibleNodeCount(scale: Float, total: Int, base: Int = BASE_VISIBLE): Int =
    (base * scale.coerceAtLeast(1f).pow(2)).roundToInt().coerceIn(base.coerceAtMost(total), total)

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
    /** KI-Beschreibungen je Paar (a, b) – beim ausgewählten Knoten an den Linien angezeigt */
    relations: Map<Pair<String, String>, Relation> = emptyMap(),
    /** Färbung je Knoten (Gesamtnetz: Gruppe, Art oder Bubble-Schwerpunkt); Standard = Gruppe */
    nodeColor: ((NetworkNode) -> Color)? = null,
    /** Knotengröße (dichte Netze kleiner) und ob Knoten beim Hineinzoomen mitwachsen */
    nodeSize: Float = 1f,
    growWithZoom: Boolean = true,
) {
    val hasCenter = net.center.isNotEmpty()
    val measurer = rememberTextMeasurer()
    val cs = MaterialTheme.colorScheme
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
                    val new = (old * gestureZoom).coerceIn(MIN_SCALE * zoom.fitScale, zoom.maxScale * zoom.fitScale)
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
                        val new = (old * 2f).coerceAtMost(zoom.maxScale * zoom.fitScale)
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
        // Maßstab nur aus der Breite: ändert sich die Höhe (Detailkarte, Tastatur), bleibt die Ansicht stehen
        val base = size.width / 2f
        zoom.base = base
        if (!zoom.fitted && size.width > 0f && net.nodes.isNotEmpty()) {
            // Startansicht: die wichtigsten Knoten (samt Mitte) formatfüllend einpassen (rechts Platz für Beschriftungen)
            val top = net.nodes.filter { it.rank <= zoom.baseVisible }
            val xs = top.map { it.x } + if (hasCenter) listOf(0.0) else emptyList()
            val ys = top.map { it.y } + if (hasCenter) listOf(0.0) else emptyList()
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

        val visibleCount = visibleNodeCount(rel, net.nodes.size, zoom.baseVisible)
        // nur Knoten auf dem Bildschirm (mit Rand) – nötig für Netze mit Tausenden Namen
        val margin = 60.dp.toPx()
        val pos = HashMap<String, Offset>()
        if (hasCenter) pos[net.center] = c
        net.nodes.forEach {
            if (it.rank <= visibleCount || it.name == selected || it.name in neighbors) {
                val p = screen(it.x, it.y)
                if (p.x > -margin && p.x < size.width + margin && p.y > -margin && p.y < size.height + margin) pos[it.name] = p
            }
        }
        val visible = pos.keys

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
        val growth = if (growWithZoom) rel.coerceAtLeast(1f).pow(0.25f) else 1f
        val radius = HashMap<String, Float>()
        net.nodes.filter { it.name in visible }.sortedByDescending { it.rank }.forEach { n ->
            val p = pos[n.name] ?: return@forEach
            val r = ((3.5f + 9f * sqrt(n.count.toFloat() / maxCount)) * growth * nodeSize).dp.toPx()
            radius[n.name] = r
            val dim = selected != null && n.name != selected && n.name !in neighbors
            val col = (nodeColor?.invoke(n) ?: groupColor(n.community, otherColor)).let { if (dim) it.copy(alpha = 0.25f) else it }
            drawNode(nodeShape(n.kind ?: if (n.person) "person" else null), p, r + 1.5.dp.toPx(), bg)
            drawNode(nodeShape(n.kind ?: if (n.person) "person" else null), p, r, col)
            if (n.name == selected) drawCircle(highlight, r + 4.dp.toPx(), p, style = androidx.compose.ui.graphics.drawscope.Stroke(2.dp.toPx()))
        }
        val cr = if (hasCenter) (14f * growth).dp.toPx() else 0f
        if (hasCenter) {
            drawCircle(bg, cr + 2.dp.toPx(), c)
            drawCircle(highlight, cr, c)
        }

        // Beschriftungen nach Wichtigkeit; überlappende entfallen. Ausgewählter Knoten und Nachbarn haben Vorrang.
        // Knoten gelten als Hindernisse, damit keine Beschriftung über einem anderen Kreis liegt.
        val obstacles = radius.mapNotNull { (n, r) -> pos[n]?.let { n to Rect(it, r) } } + if (hasCenter) listOf(net.center to Rect(c, cr)) else emptyList()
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
            val rects = candidates.map { Rect(it, androidx.compose.ui.geometry.Size(w, h)) }
            // erzwungene Beschriftung (Mitte, Auswahl): sonst die Position mit den wenigsten Überschneidungen
            val rect = rects.firstOrNull { free(it) } ?: if (force) rects.minBy { r0 ->
                placed.count { it.overlaps(r0) } + obstacles.count { (n, o) -> n != owner && o.overlaps(r0) } +
                    (if (r0.left < 0f || r0.right > size.width || r0.top < 0f || r0.bottom > size.height) 10 else 0)
            } else return
            placed += rect
            drawRect(bg.copy(alpha = 0.65f), rect.topLeft, rect.size)
            drawText(m, topLeft = rect.topLeft)
        }
        val centerStyle = TextStyle(fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = cs.onSurface)
        if (hasCenter) label(net.center, c, cr, centerStyle, force = true, owner = net.center)
        // höchstens 300 Beschriftungsversuche je Bild (Kollisionsprüfung wächst quadratisch)
        val order = net.nodes.filter { it.name in visible }.sortedWith(
            compareBy({ if (it.name == selected) 0 else if (it.name in neighbors) 1 else 2 }, { it.rank }),
        ).take(300)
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
        if (selected != null && relations.isNotEmpty()) {
            val relStyle = TextStyle(fontSize = 10.sp, color = highlight, fontWeight = FontWeight.Medium)
            shown.filter { it.a == selected || it.b == selected }.sortedByDescending { it.strength }.forEach { e ->
                val rel = relations[e.a to e.b] ?: relations[e.b to e.a] ?: return@forEach
                val p1 = pos[e.a] ?: return@forEach
                val p2 = pos[e.b] ?: return@forEach
                val mid = Offset((p1.x + p2.x) / 2f, (p1.y + p2.y) / 2f)
                val m = measurer.measure(rel.label.take(28), relStyle)
                val rect = Rect(Offset(mid.x - m.size.width / 2f, mid.y - m.size.height / 2f),
                    androidx.compose.ui.geometry.Size(m.size.width.toFloat(), m.size.height.toFloat()))
                if (placed.any { it.overlaps(rect) } || obstacles.any { (_, o) -> o.overlaps(rect) } ||
                    rect.left < 0f || rect.right > size.width || rect.top < 0f || rect.bottom > size.height) return@forEach
                placed += rect
                drawRect(bg.copy(alpha = 0.85f), rect.topLeft, rect.size)
                drawText(m, topLeft = rect.topLeft)
            }
        }
        hitPositions = pos.filterKeys { it != net.center }
    }
}

/** Gedeckte, gut unterscheidbare Gruppenfarben (kategorisch, ohne Wertung; nicht die Bubble-Farben). */
private val GROUP_COLORS = listOf(
    Color(0xFF6F9BC4), Color(0xFFD9A35B), Color(0xFF8DB38B), Color(0xFFB58BC4),
    Color(0xFFC98A7D), Color(0xFF7FB7B2), Color(0xFFC4B76F), Color(0xFF9C9FD6),
)

fun groupColor(community: Int, fallback: Color): Color = if (community in GROUP_COLORS.indices) GROUP_COLORS[community] else fallback

/** Form je Art: Person ●, Partei/Organisation ■, Ort ◆, sonst ●. */
enum class NodeShape { CIRCLE, SQUARE, DIAMOND }

fun nodeShape(kind: String?): NodeShape = when (kind) {
    "party", "organization" -> NodeShape.SQUARE
    "place" -> NodeShape.DIAMOND
    else -> NodeShape.CIRCLE
}

private fun androidx.compose.ui.graphics.drawscope.DrawScope.drawNode(shape: NodeShape, p: Offset, r: Float, color: Color) {
    when (shape) {
        NodeShape.CIRCLE -> drawCircle(color, r, p)
        NodeShape.SQUARE -> {
            val h = r * 0.9f
            drawRoundRect(color, Offset(p.x - h, p.y - h), androidx.compose.ui.geometry.Size(2 * h, 2 * h),
                androidx.compose.ui.geometry.CornerRadius(h * 0.3f))
        }
        NodeShape.DIAMOND -> {
            val path = androidx.compose.ui.graphics.Path().apply {
                moveTo(p.x, p.y - r * 1.15f); lineTo(p.x + r * 1.15f, p.y); lineTo(p.x, p.y + r * 1.15f); lineTo(p.x - r * 1.15f, p.y); close()
            }
            drawPath(path, color)
        }
    }
}

@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun NetworkLegend(net: ActorNetwork, shown: Int?, groupTitles: Map<String, String> = emptyMap(), onGroup: ((String) -> Unit)? = null) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val col = MaterialTheme.colorScheme.onSurfaceVariant
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
        Canvas(Modifier.size(10.dp)) { drawNode(NodeShape.CIRCLE, center, size.minDimension / 2.2f, col) }
        Text("Person", style = MaterialTheme.typography.labelSmall, color = muted)
        Spacer(Modifier.width(4.dp))
        Canvas(Modifier.size(10.dp)) { drawNode(NodeShape.SQUARE, center, size.minDimension / 2.2f, col) }
        Text("Partei/Organisation", style = MaterialTheme.typography.labelSmall, color = muted)
        Spacer(Modifier.width(4.dp))
        Canvas(Modifier.size(10.dp)) { drawNode(NodeShape.DIAMOND, center, size.minDimension / 2.6f, col) }
        Text("Ort", style = MaterialTheme.typography.labelSmall, color = muted)
        if (shown != null) {
            Spacer(Modifier.weight(1f))
            Text("$shown von ${net.nodes.size}", style = MaterialTheme.typography.labelSmall, color = muted)
        }
    }
    // Gruppen: Farbe + Name (KI-Gruppenname, sonst die zwei wichtigsten Mitglieder); Antippen wählt das wichtigste Mitglied
    val groups = net.nodes.filter { it.community in GROUP_COLORS.indices }.groupBy { it.community }.toSortedMap()
    if (groups.isNotEmpty()) androidx.compose.foundation.layout.FlowRow(
        Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        groups.forEach { (g, members) ->
            val top = members.sortedBy { it.rank }
            val title = groupTitles[g.toString()] ?: top.take(2).joinToString(", ") { it.name }
            Row(verticalAlignment = Alignment.CenterVertically,
                modifier = if (onGroup != null) Modifier.clickable { onGroup(top.first().name) } else Modifier) {
                Box(Modifier.size(9.dp).clip(CircleShape).background(groupColor(g, Color.Gray)))
                Spacer(Modifier.width(4.dp))
                Text(title, style = MaterialTheme.typography.labelSmall, color = muted, maxLines = 1)
            }
        }
    }
}

/** Gruppen als eine wischbare Zeile (Vollbild); Antippen wählt das wichtigste Mitglied. */
@Composable
private fun GroupChips(net: ActorNetwork, titles: Map<String, String>, onGroup: (String) -> Unit) {
    val groups = net.nodes.filter { it.community in GROUP_COLORS.indices }.groupBy { it.community }.toSortedMap().toList()
    if (groups.isEmpty()) return
    androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(vertical = 2.dp)) {
        items(groups.size) { i ->
            val (g, members) = groups[i]
            val top = members.sortedBy { it.rank }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { onGroup(top.first().name) }.padding(vertical = 4.dp)) {
                Box(Modifier.size(9.dp).clip(CircleShape).background(groupColor(g, Color.Gray)))
                Spacer(Modifier.width(4.dp))
                Text(titles[g.toString()] ?: top.take(2).joinToString(", ") { it.name }, style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
            }
        }
    }
}

/** Vorschau auf der Akteursseite (ohne Gesten, damit die Seite scrollbar bleibt); Antippen öffnet die Vollansicht. */
@Composable
fun NetworkPreview(net: ActorNetwork, onExpand: () -> Unit) {
    val zoom = remember(net) { NetworkZoom() }
    Column {
        NetworkGraph(net, zoom, Modifier.fillMaxWidth().heightIn(min = 300.dp, max = 300.dp), interactive = false, onTapAnywhere = onExpand)
        NetworkLegend(net, visibleNodeCount(zoom.relative, net.nodes.size))
        OutlinedButton(onClick = onExpand, modifier = Modifier.padding(top = 6.dp)) { Text("Ganzes Netzwerk erkunden") }
    }
}

/** Linienstufen: Quantil der Stärken, ab dem Linien gezeigt werden (Hineinzoomen senkt es zusätzlich). */
private val LINE_LEVELS = listOf("Starke" to 0.7f, "Mittel" to 0.3f, "Alle" to 0f)

/** Vollbild: Pinch-Zoom, Verschieben, Doppeltippen; Antippen wählt einen Knoten und zeigt seine Beziehungen. */
@Composable
fun NetworkScreen(vm: AppViewModel, name: String, days: Int, onBack: () -> Unit, onOpenActor: (String) -> Unit) {
    var net by remember(name, days) { mutableStateOf<ActorNetwork?>(null) }
    var error by remember(name, days) { mutableStateOf<String?>(null) }
    var rel by remember(name, days) { mutableStateOf<ActorRelations?>(null) }
    var poll by remember { mutableStateOf(0) }
    LaunchedEffect(name, days) { vm.actorInsights(name, days).onSuccess { net = it.network }.onFailure { error = it.message } }
    LaunchedEffect(name, days, poll) {
        vm.actorRelations(name, days).onSuccess { rel = it }
        // läuft die KI-Beschreibung, alle 3 s nachsehen
        while (rel?.status == "running") {
            kotlinx.coroutines.delay(3000)
            vm.actorRelations(name, days).onSuccess { rel = it }
        }
    }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var lastLevel by remember { mutableStateOf("top") }
    var lastRefresh by remember { mutableStateOf(false) }
    fun start(override: Boolean, level: String = lastLevel, refresh: Boolean = lastRefresh) = scope.launch {
        lastLevel = level; lastRefresh = refresh
        rel = (rel ?: ActorRelations()).copy(status = "running", progress = null)
        vm.startActorRelations(name, days, override, level, refresh).onFailure { rel = (rel ?: ActorRelations()).copy(status = "error", detail = it.message) }
        poll++
    }
    // Beschreibungen auch während eines Laufs zeigen (Bestand bleibt, neue kommen dazu)
    val relMap = remember(rel) { rel?.relations.orEmpty().associateBy { it.a to it.b } }
    val zoom = remember { NetworkZoom() }
    var selected by remember { mutableStateOf<String?>(null) }
    var level by remember { mutableStateOf(1) }
    var edgeCount by remember { mutableStateOf(0) }
    var info by remember { mutableStateOf(false) }
    Scaffold(topBar = {
        SimpleTopBar(name, onBack) {
            IconButton(onClick = { info = true }) { Icon(Icons.Filled.Info, "Erklärung") }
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
            if (info) NetworkInfoDialog(n, days, rel?.groups.orEmpty()) { info = false }
            val muted = MaterialTheme.colorScheme.onSurfaceVariant
            Column(Modifier.padding(horizontal = 16.dp)) {
                Text("Netzwerk der Ko-Nennungen · ${n.articles} Artikel · $days Tage", style = MaterialTheme.typography.labelMedium, color = muted)
                // Linienstufen und Gruppen in einer Zeile (Gruppen wischbar)
                Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 4.dp)) {
                    LINE_LEVELS.forEachIndexed { i, (label, _) ->
                        androidx.compose.material3.FilterChip(
                            selected = level == i, onClick = { level = i }, label = { Text(label) },
                            modifier = Modifier.padding(end = 6.dp),
                        )
                    }
                }
                GroupChips(n, rel?.groups.orEmpty()) { selected = it }
                RelationsBar(rel, onLevel = { lv, refresh -> start(false, lv, refresh) }, onOverBudget = { start(true) })
            }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                NetworkGraph(n, zoom, Modifier.fillMaxSize(), selected = selected, onSelect = { selected = it },
                    strictness = LINE_LEVELS[level].second, onEdgeCount = { if (it != edgeCount) edgeCount = it }, relations = relMap)
                // Zähler unten links, Zoom-Knöpfe unten rechts
                Text("${visibleNodeCount(zoom.relative, n.nodes.size)} von ${n.nodes.size} Namen · $edgeCount Linien",
                    style = MaterialTheme.typography.labelSmall, color = muted,
                    modifier = Modifier.align(Alignment.BottomStart).padding(12.dp)
                        .background(MaterialTheme.colorScheme.background.copy(alpha = 0.8f), RoundedCornerShape(6.dp)).padding(horizontal = 6.dp, vertical = 2.dp))
                Column(Modifier.align(Alignment.BottomEnd).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    ZoomButton("+", "Vergrößern") { zoom.zoomBy(1.6f) }
                    ZoomButton("−", "Verkleinern") { zoom.zoomBy(1 / 1.6f) }
                    ZoomButton("⤢", "Alles einpassen") { zoom.reset(); selected = null }
                }
            }
            selected?.let { sel -> NodeDetail(n, sel, relMap, onClose = { selected = null }, onSelect = { selected = it }, onOpen = { onOpenActor(sel) }) }
        }
    }
}

@Composable
private fun ZoomButton(symbol: String, description: String, onClick: () -> Unit) {
    androidx.compose.material3.Surface(
        onClick = onClick, shape = CircleShape, color = MaterialTheme.colorScheme.surfaceContainerHigh,
        tonalElevation = 2.dp, shadowElevation = 2.dp,
        modifier = Modifier.size(40.dp).semanticsDescription(description),
    ) {
        Box(contentAlignment = Alignment.Center) { Text(symbol, style = MaterialTheme.typography.titleMedium) }
    }
}

private fun Modifier.semanticsDescription(d: String) = this.then(
    Modifier.semantics { contentDescription = d },
)

/** Erklärung und Legende (statt dauerhaftem Text über der Grafik). */
@Composable
private fun NetworkInfoDialog(net: ActorNetwork, days: Int, groupTitles: Map<String, String>, onDismiss: () -> Unit) {
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = { androidx.compose.material3.TextButton(onClick = onDismiss) { Text("Schließen") } },
        title = { Text("So liest du das Netzwerk") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("${net.nodes.size} Namen, die in ${net.articles} Artikeln der letzten $days Tage zusammen mit ${net.center} vorkommen.",
                    style = MaterialTheme.typography.bodyMedium)
                Text("• Größe: wie oft der Name zusammen mit ${net.center} genannt wird.\n" +
                    "• Linie: beide stehen " + (if (net.unit == "sentence") "im selben Satz" else "im selben Artikel") +
                    " deutlich öfter, als bei Zufall zu erwarten – je dicker, desto stärker.\n" +
                    "• Farbe: automatisch erkannte Gruppe eng verknüpfter Namen.\n" +
                    "• Hineinzoomen zeigt weitere, seltener genannte Namen; „Starke/Mittel/Alle“ regelt die Linien.\n" +
                    "• Antippen wählt einen Namen und zeigt seine Beziehungen: Balken = Stärke (gemeinsame " +
                    (if (net.unit == "sentence") "Sätze" else "Artikel") + " im Verhältnis dazu, wie oft beide vorkommen), " +
                    "× = so viel häufiger gemeinsam als bei Zufall.\n" +
                    "• KI-Beschreibungen entstehen nur aus den Sätzen, in denen beide Namen stehen; Belege kommen aus der Datenbank und werden geprüft.", style = MaterialTheme.typography.bodySmall)
                NetworkLegend(net, null, groupTitles)
            }
        },
    )
}

private val LEVEL_LABELS = mapOf("top" to "Wichtigste", "more" to "Erweitert", "all" to "Alle")

/**
 * KI-Beschreibung als schmale Leiste: Lesehilfe (einklappbar) mit Stand und Stufen-Knöpfe „Wichtigste/Erweitert/Alle“.
 * Jede Stufe beschreibt nur die noch fehlenden Paare (Preis je Knopf); fertige Stufen tragen ein Häkchen.
 */
@Composable
private fun RelationsBar(rel: ActorRelations?, onLevel: (level: String, refresh: Boolean) -> Unit, onOverBudget: () -> Unit) {
    val r = rel ?: return
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    var open by remember { mutableStateOf(false) }
    var askBudget by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(10.dp)
    val running = r.status == "running"
    val blocked = r.status == "blocked" && isBudgetBlock(r.detail)
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp).background(MaterialTheme.colorScheme.surfaceContainer, shape).padding(horizontal = 10.dp, vertical = 6.dp)) {
        Row(Modifier.fillMaxWidth().clickable(enabled = r.summary != null) { open = !open }, verticalAlignment = Alignment.CenterVertically) {
            Text(
                when {
                    r.relations.isNotEmpty() -> "KI-Lesehilfe · ${r.relations.size} von ${r.totalPairs ?: "?"} Beziehungen benannt"
                    else -> "Beziehungen benennen (KI)"
                },
                style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f),
            )
            if (r.summary != null) Text(if (open) "weniger" else "mehr", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
        }
        r.summary?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, maxLines = if (open) Int.MAX_VALUE else 2,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        }
        if (open && r.createdAt != null) AnalysisStamp(
            label = "KI-Beschreibung", analyzedAt = r.createdAt, model = r.model,
            basis = "${r.units ?: 0} Sätze aus ${r.articles ?: 0} Artikeln", newCount = 0, newSources = 0,
            newerHint = if (r.stale) "Älter als 24 Stunden – das Netz hat sich womöglich verändert." else null,
            extra = r.costEur?.let { "Kosten bisher: ${euro(it, 3)}" },
            actionLabel = "Alles neu erstellen", onAction = { onLevel(r.levelsDone.lastOrNull() ?: "top", true) },
        ) else if (r.createdAt != null) Text(
            "Stand ${ageText(r.createdAt)} · ${modelName(r.model ?: "")} · ${r.units ?: 0} Sätze" + if (r.partial) " · unvollständig" else "",
            style = MaterialTheme.typography.labelSmall, color = muted,
        )
        when {
            running -> Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(8.dp))
                Text("KI benennt Beziehungen" + (r.progress?.let { " · $it" } ?: "") + " …", style = MaterialTheme.typography.bodySmall, color = muted)
            }
            blocked -> Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Budget erreicht", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, modifier = Modifier.weight(1f))
                androidx.compose.material3.TextButton(onClick = { askBudget = true }) { Text("Trotzdem") }
            }
            r.status == "error" || r.status == "refused" -> Text("Fehlgeschlagen: ${r.detail ?: r.status}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            r.status == "empty" -> Text(r.detail ?: "Keine Verbindungen zum Beschreiben.", style = MaterialTheme.typography.bodySmall, color = muted)
        }
        // Stufen-Knöpfe: Anzahl Paare und Preis für die noch fehlenden; fertig = Häkchen
        if (r.levels.isNotEmpty() && r.status != "empty") Row(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            r.levels.distinctBy { it.pairs }.forEach { lv ->
                val done = lv.new == 0
                androidx.compose.material3.FilterChip(
                    selected = done, enabled = !running && !done,
                    onClick = { onLevel(lv.key, false) },
                    label = {
                        Column(Modifier.padding(vertical = 4.dp)) {
                            Text(LEVEL_LABELS[lv.key] ?: lv.key, style = MaterialTheme.typography.labelMedium, maxLines = 1)
                            // Anzahl Paare der Stufe; Preis gilt nur für die noch fehlenden
                            Text("${lv.pairs} · " + if (done) "fertig" else euro(lv.quoteEur, 3), style = MaterialTheme.typography.labelSmall,
                                color = muted, maxLines = 1, softWrap = false)
                        }
                    },
                    leadingIcon = null,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
    if (askBudget) androidx.compose.material3.AlertDialog(
        onDismissRequest = { askBudget = false },
        title = { Text("Budget überschreiten?") },
        text = { Text("Das Budget ist erreicht. Trotzdem erstellen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.") },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { askBudget = false; onOverBudget() }) { Text("Trotzdem") } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { askBudget = false }) { Text("Abbrechen") } },
    )
}

@Composable
private fun NodeDetail(
    net: ActorNetwork, name: String, relations: Map<Pair<String, String>, Relation>,
    onClose: () -> Unit, onSelect: (String) -> Unit, onOpen: () -> Unit,
) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val node = net.nodes.firstOrNull { it.name == name } ?: return
    val links = net.edges.filter { (it.a == name || it.b == name) && it.a != net.center }
        .map { (if (it.a == name) it.b else it.a) to it }.sortedByDescending { it.second.strength }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(
        Modifier.fillMaxWidth().heightIn(max = 320.dp).background(MaterialTheme.colorScheme.surfaceContainer, RoundedCornerShape(topStart = 16.dp, topEnd = 16.dp))
            .verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            IconButton(onClick = onClose) { Icon(Icons.Filled.Close, "Schließen") }
        }
        Text(
            listOfNotNull(kindLabel(node.kind), "in ${node.count} von ${net.articles} Artikeln zusammen mit ${net.center} (Rang ${node.rank})").joinToString(" · "),
            style = MaterialTheme.typography.bodySmall, color = muted,
        )
        if (links.isNotEmpty()) {
            Text("Beziehungen im Netz", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp, bottom = 2.dp))
            links.take(12).forEach { (other, e) ->
                val r = relations[name to other] ?: relations[other to name]
                Column(Modifier.fillMaxWidth().clickable { onSelect(other) }.padding(vertical = 5.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(other, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1)
                        Box(Modifier.size(width = 60.dp, height = 6.dp).clip(RoundedCornerShape(3.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
                            Box(Modifier.fillMaxSize(e.strength.toFloat().coerceIn(0.03f, 1f)).background(MaterialTheme.colorScheme.primary))
                        }
                        Text("${e.weight} gem." + if (e.lift > 0) String.format(Locale.GERMAN, " · %.1f×", e.lift) else "",
                            style = MaterialTheme.typography.labelSmall, color = muted, maxLines = 1,
                            modifier = Modifier.width(104.dp).padding(start = 6.dp))
                    }
                    if (r != null) {
                        Text(r.label, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
                        if (r.description.isNotBlank()) Text(r.description, style = MaterialTheme.typography.bodySmall)
                        val src = r.evidence.associateBy { it.articleId }
                        EvidenceBadge(r.check) { id -> src[id]?.let { it.source to it.url } }
                        if (r.evidence.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            r.evidence.take(3).forEach { ev ->
                                Text(ev.source, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.secondary,
                                    textDecoration = androidx.compose.ui.text.style.TextDecoration.Underline,
                                    modifier = Modifier.clickable { openUrl(ctx, ev.url) })
                            }
                        }
                    }
                }
            }
            if (relations.isNotEmpty()) Text("Beschreibungen: KI aus den Sätzen · Belege aus der Datenbank",
                style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 2.dp))
        }
        if (links.isEmpty()) Text(
            "Keine auffällige Einzelbeziehung: Der Name kommt mit vielen anderen etwa so oft vor, wie bei Zufall zu erwarten.",
            style = MaterialTheme.typography.bodySmall, color = muted, modifier = Modifier.padding(top = 6.dp),
        )
        OutlinedButton(onClick = onOpen, modifier = Modifier.padding(top = 6.dp)) { Text("Profil von ${name.take(24)} öffnen") }
    }
}

private fun kindLabel(kind: String?): String? = when (kind) {
    "person" -> "Person"; "party" -> "Partei"; "organization" -> "Organisation"; "place" -> "Ort"; "event" -> "Ereignis"
    else -> null
}

@Suppress("unused")
private fun pctStr(x: Double) = String.format(Locale.GERMAN, "%.0f %%", x * 100)

package net.jandev.parallax.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.Coverage
import java.time.Duration
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

fun bubbleColor(hex: String): Color = runCatching { Color(android.graphics.Color.parseColor(hex)) }.getOrDefault(Color.Gray)

/**
 * Kompakter Bubble-Balken: ein Segment je Bubble (feste Reihenfolge), Deckkraft = Abdeckung.
 * Leere Segmente sind sichtbar ausgespart – so fallen Blindspots auf einen Blick auf.
 */
@Composable
fun BubbleBar(bubbles: List<Bubble>, coverage: List<Coverage>, blind: List<Int>, modifier: Modifier = Modifier, height: Int = 8) {
    val byId = coverage.associateBy { it.bubbleId }
    Row(modifier.fillMaxWidth().height(height.dp), horizontalArrangement = Arrangement.spacedBy(3.dp)) {
        bubbles.forEach { b ->
            val c = byId[b.id]
            val shape = RoundedCornerShape(2.dp)
            val base = Modifier.weight(1f).fillMaxHeight().clip(shape)
            when {
                c != null -> Box(base.background(bubbleColor(b.color).copy(alpha = (0.25f + 0.75f * c.coverage.toFloat()).coerceAtMost(1f))))
                b.id in blind -> Box(base.border(1.dp, MaterialTheme.colorScheme.error.copy(alpha = 0.7f), shape))
                else -> Box(base.background(MaterialTheme.colorScheme.surfaceVariant))
            }
        }
    }
}

@Composable
fun BubbleLegendRow(bubble: Bubble, coverage: Coverage?, isBlind: Boolean) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(bubbleColor(bubble.color)))
        Spacer(Modifier.width(10.dp))
        Text(bubble.name, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
        val label = when {
            coverage != null -> "${coverage.sourceCount} Quelle${if (coverage.sourceCount == 1) "" else "n"} · ${(coverage.coverage * 100).toInt()} %"
            isBlind -> "Blindspot"
            else -> "–"
        }
        Text(
            label,
            style = MaterialTheme.typography.labelMedium,
            color = if (isBlind && coverage == null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
fun Tag(text: String, color: Color = MaterialTheme.colorScheme.onSurfaceVariant) {
    Text(
        text.uppercase(Locale.GERMAN),
        style = MaterialTheme.typography.labelSmall,
        color = color,
        modifier = Modifier.border(1.dp, color.copy(alpha = 0.4f), RoundedCornerShape(3.dp)).padding(horizontal = 5.dp, vertical = 1.dp),
    )
}

@Composable
fun SectionLabel(text: String, modifier: Modifier = Modifier) {
    Column(modifier.padding(top = 20.dp, bottom = 8.dp)) {
        Text(text.uppercase(Locale.GERMAN), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

private val timeFmt = DateTimeFormatter.ofPattern("dd.MM. HH:mm", Locale.GERMAN)

fun relativeTime(iso: String?): String {
    if (iso == null) return ""
    val t = runCatching { OffsetDateTime.parse(iso) }.getOrNull() ?: return ""
    val d = Duration.between(t, OffsetDateTime.now())
    return when {
        d.toMinutes() < 1 -> "gerade eben"
        d.toMinutes() < 60 -> "vor ${d.toMinutes()} Min."
        d.toHours() < 24 -> "vor ${d.toHours()} Std."
        else -> t.atZoneSameInstant(java.time.ZoneId.systemDefault()).format(timeFmt)
    }
}

fun blindspotLabel(side: String?): String = when (side) {
    "left" -> "Blindspot · fehlt links"
    "right" -> "Blindspot · fehlt rechts"
    else -> "Blindspot"
}

/** Kompakter, umrandeter Chip ohne Mindest-Tippfläche (für dichte FlowRows). */
@Composable
fun CompactChip(onClick: () -> Unit, content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) {
    val shape = RoundedCornerShape(8.dp)
    Row(
        Modifier.clip(shape).border(1.dp, MaterialTheme.colorScheme.outline, shape)
            .clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        content = content,
    )
}

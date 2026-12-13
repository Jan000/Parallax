package net.jandev.parallax.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val dayFmt = DateTimeFormatter.ofPattern("dd.MM.")
private val Amber = Color(0xFFD08A2E)

/** Zeitraum der verwendeten Quellen, z. B. „03.12.–06.12.“ oder „06.12.“. */
fun dateRange(from: String?, to: String?): String? {
    fun d(s: String?) = s?.let { runCatching { OffsetDateTime.parse(it).atZoneSameInstant(ZoneId.systemDefault()).format(dayFmt) }.getOrNull() }
    val a = d(from) ?: return d(to)
    val b = d(to) ?: return a
    return if (a == b) a else "$a–$b"
}

/** Alter als „vor 5 Std.“ bzw. ab einem Tag „vor 3 Tagen“ (relativeTime zeigt dann ein Datum, das neben dem absoluten doppelt wäre). */
fun ageText(iso: String): String {
    val t = runCatching { OffsetDateTime.parse(iso) }.getOrNull() ?: return ""
    val days = java.time.Duration.between(t, OffsetDateTime.now()).toDays()
    return when {
        days < 1 -> relativeTime(iso)
        days == 1L -> "vor 1 Tag"
        else -> "vor $days Tagen"
    }
}

/** Datenbasis einer Analyse als Text: „10 Artikel aus 8 Quellen (03.12.–05.12.), 3 davon nur Teaser“. */
fun basisText(articles: Int, sources: Int, from: String?, to: String?, teasers: Int = 0): String =
    "$articles Artikel aus $sources Quellen" + (dateRange(from, to)?.let { " ($it)" } ?: "") +
        (if (teasers > 0) ", $teasers davon nur Teaser" else "")

/**
 * Einheitlicher Kopf jeder KI-Analyse: wann, womit, auf welcher Grundlage – und ob es seitdem Neues gibt.
 * [newCount] = seither eingegangene passende Artikel; [newerHint] = z. B. „Es gibt eine neuere Analyse“.
 */
@Composable
fun AnalysisStamp(
    label: String,
    analyzedAt: String,
    model: String?,
    basis: String,
    newCount: Int,
    newSources: Int,
    newerHint: String? = null,
    extra: String? = null,
    actionLabel: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val outdated = newCount > 0 || newerHint != null
    Card(
        Modifier.fillMaxWidth().padding(top = 10.dp),
        colors = CardDefaults.cardColors(
            containerColor = if (outdated) Amber.copy(alpha = 0.12f) else MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f),
        ),
    ) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
            Text("$label vom ${absoluteTime(analyzedAt)} · ${ageText(analyzedAt)}", style = MaterialTheme.typography.labelLarge)
            Text(
                listOfNotNull(model?.let { modelName(it) }, "Grundlage: $basis").joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            extra?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            if (!outdated) {
                Text("✓ Aktuell – seitdem keine neuen Artikel", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.padding(top = 4.dp))
            } else {
                if (newCount > 0) Text(
                    "Seitdem $newCount neue Artikel" + (if (newSources > 0) ", davon aus $newSources bisher nicht berücksichtigten Quellen" else "") +
                        " – die Analyse kennt sie nicht.",
                    style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold, color = Amber, modifier = Modifier.padding(top = 4.dp),
                )
                newerHint?.let { Text(it, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold, color = Amber) }
                if (actionLabel != null && onAction != null) TextButton(onClick = onAction) { Text(actionLabel) }
            }
        }
    }
}

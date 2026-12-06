package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import net.jandev.parallax.data.ExplainOut

private val LEVELS = listOf("einfach" to "Einfach erklärt", "standard" to "Standard", "experte" to "Für Fortgeschrittene")

/** „Verstehen“: Erklärstufen mit Glossar, Vorgeschichte, Medienkompetenz, Fragen und Gliederung (auf Abruf, < 1 Cent). */
@Composable
fun ExplainSection(vm: AppViewModel, kind: String, refId: Long) {
    val ctx = LocalContext.current
    var level by rememberSaveable(kind, refId) { mutableStateOf<String?>(null) }
    val cache = remember(kind, refId) { mutableStateMapOf<String, ExplainOut>() }
    var error by remember(kind, refId) { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    var more by rememberSaveable(kind, refId) { mutableStateOf(false) }
    LaunchedEffect(level) {
        val lv = level ?: return@LaunchedEffect
        if (cache[lv] != null) return@LaunchedEffect
        loading = true; error = null
        vm.explain(kind, refId, lv).onSuccess { cache[lv] = it }.onFailure { error = it.message }
        loading = false
    }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    SectionLabel("Verstehen")
    androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        LEVELS.forEach { (k, l) -> FilterChip(level == k, { level = if (level == k) null else k }, label = { Text(l) }) }
    }
    if (level == null) {
        Text("Erklärung in drei Stufen mit Begriffen, Vorgeschichte und Gliederungshilfe – auf Abruf, unter 1 Cent.", style = MaterialTheme.typography.bodySmall, color = muted)
        return
    }
    if (loading) CircularProgressIndicator(Modifier.padding(8.dp))
    error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
    val e = cache[level] ?: return
    Column(Modifier.padding(top = 6.dp)) {
        MarkdownText(e.explanation, onLink = { openUrl(ctx, it) })
        if (e.whyItMatters.isNotBlank()) Text("Warum wichtig: ${e.whyItMatters}", style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 8.dp))
        if (e.background.isNotEmpty()) {
            Text("Was bisher geschah", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            e.background.forEach { ev ->
                Row(Modifier.padding(vertical = 2.dp)) {
                    Text(ev.date, style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.width(110.dp))
                    Text(ev.text, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        if (e.glossary.isNotEmpty()) {
            Text("Begriffe", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            e.glossary.forEach { g -> Text("${g.term}: ${g.explanation}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 2.dp)) }
        }
        Text(if (more) "Weniger" else "Medienkompetenz, Fragen & Gliederung", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.padding(top = 12.dp).clickable { more = !more })
        if (more) {
            if (e.mediaLiteracy.isNotBlank()) {
                Text("Warum berichten die Bubbles unterschiedlich?", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
                Text(e.mediaLiteracy, style = MaterialTheme.typography.bodySmall)
            }
            if (e.questions.isNotEmpty()) {
                Text("Selbst weiterdenken", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
                e.questions.forEach { q -> Text("• $q", style = MaterialTheme.typography.bodySmall) }
            }
            if (e.outline.isNotEmpty()) {
                Text("Gliederung für Referat/Hausarbeit", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
                e.outline.forEachIndexed { i, o -> Text("${i + 1}. $o", style = MaterialTheme.typography.bodySmall) }
            }
        }
    }
}

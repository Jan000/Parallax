package net.jandev.parallax.ui

import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import net.jandev.parallax.data.LlmProgress

/**
 * Live-Fortschritt einer laufenden Analyse: Phase, Zeit (gegen die übliche Dauer dieses Modells),
 * bereits geschriebene Abschnitte und – aufklappbar – die Zusammenfassung des Denkprozesses.
 */
@Composable
fun AnalysisProgress(p: LlmProgress?, modifier: Modifier = Modifier) {
    // Zeit lokal weiterzählen, damit die Anzeige zwischen den Abfragen nicht springt
    var tick by remember { mutableLongStateOf(0L) }
    var base by remember { mutableStateOf<Pair<Long, Long>?>(null) }
    LaunchedEffect(p?.elapsedMs) { base = p?.let { it.elapsedMs to System.currentTimeMillis() } }
    LaunchedEffect(p?.finishedAt) { while (p?.finishedAt == null) { delay(250); tick++ } }
    val elapsed = base?.let { (ms, at) -> if (p?.finishedAt != null) ms else ms + (System.currentTimeMillis() - at) }?.also { tick } ?: 0L
    var showThinking by remember { mutableStateOf(false) }

    Column(
        modifier.fillMaxWidth().padding(top = 12.dp)
            .border(1.dp, MaterialTheme.colorScheme.outlineVariant, RoundedCornerShape(8.dp)).padding(12.dp),
    ) {
        val title = when {
            p == null -> "Starte …"
            p.finishedAt != null -> if (p.status == "ok") "Fertig" else "Beendet (${p.status})"
            p.phase == "thinking" -> "Denkt nach …"
            p.phase == "writing" -> "Schreibt: ${p.sectionLabel ?: "…"}"
            else -> "Wartet auf erste Antwort …"
        }
        Text(title + (p?.let { " · ${modelName(it.model)}" } ?: ""), style = MaterialTheme.typography.titleSmall)

        val expected = p?.expectedMs
        if (expected != null && expected > 0) {
            LinearProgressIndicator(
                progress = { (elapsed.toFloat() / expected).coerceIn(0f, if (p.finishedAt != null) 1f else 0.95f) },
                modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
            )
            Text(
                "${elapsed / 1000} s · üblich ca. ${expected / 1000} s" + if (elapsed > expected * 1.3 && p.finishedAt == null) " – dauert länger als sonst" else "",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            if (p?.finishedAt == null) LinearProgressIndicator(Modifier.fillMaxWidth().padding(vertical = 6.dp))
            Text("${elapsed / 1000} s", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }

        p?.headline?.let { Text("„$it“", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp)) }
        if (p != null && p.counts.isNotEmpty()) {
            Text(
                "Bisher: " + p.counts.joinToString(" · ") { "${it.label} ${it.count}" },
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        if (p != null && p.thinking.isNotBlank()) {
            Text(
                if (showThinking) "Gedankengang ausblenden" else "Gedankengang anzeigen (Zusammenfassung)",
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.padding(top = 8.dp).clickable { showThinking = !showThinking },
            )
            if (showThinking) {
                val scroll = rememberScrollState()
                LaunchedEffect(p.thinking.length) { scroll.scrollTo(scroll.maxValue) }
                Text(
                    p.thinking.trim(),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.heightIn(max = 260.dp).verticalScroll(scroll).padding(top = 4.dp),
                )
            } else {
                Text(
                    p.thinking.trim().lines().lastOrNull { it.isNotBlank() } ?: "",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp),
                )
            }
        }
    }
}

/**
 * Gespeicherter Gedankengang einer fertigen Analyse (Zusammenfassung von Anthropic, meist englisch),
 * aufklappbar; auf Wunsch einmalig ins Deutsche übersetzen (Haiku, < 1 Cent, wird gespeichert).
 */
@Composable
fun ThinkingSection(thinking: String?, thinkingDe: String?, onTranslate: suspend () -> Result<String>) {
    if (thinking.isNullOrBlank()) return
    var open by remember { mutableStateOf(false) }
    var german by remember(thinkingDe) { mutableStateOf(thinkingDe != null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    Column(Modifier.fillMaxWidth().padding(top = 16.dp)) {
        Text(
            (if (open) "Gedankengang des Modells ausblenden" else "Gedankengang des Modells anzeigen") + " (${thinking.length / 1000 + 1}k Zeichen)",
            style = MaterialTheme.typography.labelLarge,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.clickable { open = !open },
        )
        if (!open) return@Column
        Text(
            "Zusammenfassung des Denkprozesses durch Anthropic – nicht der rohe Gedankengang." +
                if (thinkingDe == null) " Sie wird meist auf Englisch geliefert." else "",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp),
        )
        androidx.compose.foundation.layout.Row(Modifier.padding(top = 4.dp)) {
            if (thinkingDe != null) {
                androidx.compose.material3.TextButton(onClick = { german = !german }) { Text(if (german) "Original (englisch)" else "Deutsch") }
            } else if (TRANSLATE_ENABLED) {
                androidx.compose.material3.TextButton(enabled = !busy, onClick = {
                    busy = true; error = null
                    scope.launch { onTranslate().onFailure { error = it.message }; busy = false }
                }) { Text(if (busy) "Übersetze …" else "Ins Deutsche übersetzen (< 1 Cent)") }
            }
        }
        error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        Text(
            ((if (german && thinkingDe != null) thinkingDe else thinking)).trim(),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp),
        )
    }
}

/** Übersetzen per Claude wird vom Sicherheitsfilter als „reasoning_extraction“ abgelehnt (und berechnet) – vorerst aus. */
private const val TRANSLATE_ENABLED = false

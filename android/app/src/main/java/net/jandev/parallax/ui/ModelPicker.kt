package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.TextButton
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import net.jandev.parallax.data.Quote

/**
 * Modellauswahl mit Kostenangebot. „≈“ = erwartete Kosten (Eingabe exakt gezählt, Ausgabe aus bisherigen Aufrufen),
 * „höchstens“ = garantierte Obergrenze (Ausgabe ist per max_tokens hart begrenzt).
 */
@Composable
fun ModelQuotePicker(quotes: List<Quote>, selected: String, defaultModel: String, onSelect: (String) -> Unit) {
    Column {
        quotes.forEach { q ->
            Row(
                Modifier.fillMaxWidth().clickable { onSelect(q.model) }.padding(vertical = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                RadioButton(selected = selected == q.model, onClick = { onSelect(q.model) })
                Column(Modifier.weight(1f)) {
                    Text(
                        modelName(q.model) + if (q.model == defaultModel) "  · Standard" else "",
                        style = MaterialTheme.typography.bodyLarge,
                    )
                    Text(
                        "≈ ${euro(q.expectedEur, 3)} · höchstens ${euro(q.maxEur, 3)}",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    if (!q.creditOk) {
                        Text("Guthaben reicht nicht", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                    } else if (!q.withinBudget) {
                        Text("über dem Restbudget", style = MaterialTheme.typography.labelSmall, color = Color(0xFFD08A2E))
                    }
                }
            }
        }
        quotes.firstOrNull { it.model == selected }?.let { q ->
            Text(
                "Eingabe: ${q.inputTokens} Tokens" + (if (q.inputExact) " (exakt gezählt)" else " (geschätzt)") +
                    " · Ausgabe: ~${q.expectedOutputTokens}" + (if (q.outputFromHistory) " (Median bisheriger Aufrufe)" else " (Startwert)") +
                    ", max. ${q.maxOutputTokens}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
    }
}

/** Start-Knopf passend zum gewählten Angebot (sperrt bei fehlendem Key/Guthaben, verlangt Bestätigung über Budget). */
@Composable
fun StartAnalysisButton(
    q: Quote?, apiKey: Boolean, enabledExtra: Boolean = true, busy: Boolean,
    verb: String = "analysieren", busyLabel: String = "Analysiere …", onStart: (overrideBudget: Boolean) -> Unit,
) {
    val label = when {
        q == null -> "Kein Angebot"
        !apiKey -> "Kein API-Key auf dem Server"
        !q.creditOk -> "Guthaben reicht nicht"
        busy -> busyLabel
        !q.withinBudget -> "Trotz Budget starten (≈ ${euro(q.expectedEur, 3)})"
        else -> "Mit ${modelName(q.model)} $verb (≈ ${euro(q.expectedEur, 3)})"
    }
    Button(
        onClick = { q?.let { onStart(!it.withinBudget) } },
        enabled = q != null && apiKey && q.creditOk && enabledExtra && !busy,
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
    ) { Text(label) }
}

/** Sperrgrund ist ein Budget (Tages-/Monatsbudget, eigenes Tagesbudget) – nicht das Guthaben, das bleibt hart. */
fun isBudgetBlock(detail: String?): Boolean = detail?.contains("budget", ignoreCase = true) == true

/**
 * Knopf an Budget-Meldungen („Tagesbudget erreicht“ usw.): fragt nach und führt die Aktion dann bewusst über das
 * Budget hinaus aus. Das Anthropic-Guthaben prüft der Server weiterhin.
 */
@Composable
fun OverBudgetButton(
    label: String = "Trotz Budget ausführen",
    message: String = "Das Budget ist erreicht. Trotzdem ausführen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.",
    modifier: Modifier = Modifier.padding(top = 4.dp),
    enabled: Boolean = true,
    onConfirm: () -> Unit,
) {
    var ask by rememberSaveable { mutableStateOf(false) }
    OutlinedButton(onClick = { ask = true }, enabled = enabled, modifier = modifier) { Text(label) }
    if (ask) AlertDialog(
        onDismissRequest = { ask = false },
        title = { Text("Budget überschreiten?") },
        text = { Text(message) },
        confirmButton = { TextButton(onClick = { ask = false; onConfirm() }) { Text("Trotzdem") } },
        dismissButton = { TextButton(onClick = { ask = false }) { Text("Abbrechen") } },
    )
}

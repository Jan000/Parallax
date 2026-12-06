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

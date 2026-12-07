package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.unit.dp
import net.jandev.parallax.data.EvidenceCheck
import net.jandev.parallax.data.Verification

private val OK = Color(0xFF5DAE6B)
private val PART = Color(0xFFE0A23A)
private val BAD = Color(0xFFE5675C)

private fun label(v: String): Pair<String, Color>? = when (v) {
    "belegt" -> "✓ belegt" to OK
    "teilweise" -> "≈ teilweise belegt" to PART
    "nicht_belegt" -> "✗ nicht in der Quelle" to BAD
    "widerspricht" -> "✗ Quelle sagt anderes" to BAD
    "zitat_fehlt" -> "? Beleg nicht auffindbar" to PART
    else -> null
}

/** Prüfsiegel unter einer Aussage; Tippen zeigt Beleg-Zitat bzw. Abweichung. */
@Composable
fun EvidenceBadge(check: EvidenceCheck?, source: (Long) -> Pair<String, String>?) {
    val c = check ?: return
    val (text, color) = label(c.verdict) ?: return
    var open by remember { mutableStateOf(false) }
    Text(text, style = MaterialTheme.typography.labelSmall, color = color, modifier = Modifier.padding(top = 2.dp).clickable { open = true })
    if (open) {
        val ctx = LocalContext.current
        val src = c.articleId?.let(source)
        AlertDialog(
            onDismissRequest = { open = false },
            title = { Text(text.drop(2).replaceFirstChar { it.uppercase() }) },
            text = {
                Column {
                    c.quote?.let {
                        Text("„$it“", style = MaterialTheme.typography.bodyMedium, fontStyle = FontStyle.Italic)
                        src?.let { (name, _) -> Text("– $name", style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(top = 4.dp)) }
                        c.quoteSimilarity?.let { Text("Zitat leicht abweichend (Übereinstimmung ${(it * 100).toInt()} %)", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    }
                    c.note?.let { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp)) }
                    c.claimedQuote?.let { Text("Vom Prüfmodell genannt, aber nicht im Text gefunden: „$it“", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 8.dp)) }
                    Text(
                        "Automatische Prüfung: Ein KI-Modell sucht die Aussage in den verlinkten Artikeln, der Server kontrolliert, dass das Zitat wörtlich dort steht. Geprüft wird die Wiedergabe der Quellen, nicht ob die Quellen recht haben.",
                        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 12.dp),
                    )
                }
            },
            confirmButton = { TextButton(onClick = { open = false }) { Text("Schließen") } },
            dismissButton = src?.let { (_, url) -> { TextButton(onClick = { openUrl(ctx, url) }) { Text("Quelle öffnen") } } },
        )
    }
}

/** Zusammenfassung der Belegprüfung unter dem Analyse-Stand; ohne Prüfung ein Knopf zum Nachholen. */
@Composable
fun VerificationSummary(v: Verification?, busy: Boolean, onVerifyOverBudget: () -> Unit = {}, onVerify: () -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(top = 8.dp)) {
        if (v == null || v.status == "budget" || (v.status != "ok" && v.status != "partial" && v.summary.values.sum() == 0)) {
            Text(
                when {
                    busy -> "Belegprüfung läuft … (ca. 30 Sekunden)"
                    v?.status == "budget" -> "Belegprüfung übersprungen: Tagesbudget der Prüfung erreicht."
                    v != null -> "Belegprüfung fehlgeschlagen."
                    else -> "Noch keine Belegprüfung."
                },
                style = MaterialTheme.typography.bodySmall, color = muted,
            )
            if (!busy && v?.status == "budget") OverBudgetButton(
                "Trotz Budget prüfen (ca. 1 Cent)",
                "Das Tagesbudget der Belegprüfung ist erreicht. Diese Analyse trotzdem prüfen? Die Kosten werden normal verbucht.",
                onConfirm = onVerifyOverBudget,
            )
            else if (!busy) OutlinedButton(onClick = onVerify, modifier = Modifier.padding(top = 4.dp)) { Text("Belege prüfen (ca. 1 Cent)") }
            return@Column
        }
        val s = v.summary
        val total = listOf("belegt", "teilweise", "nicht_belegt", "widerspricht", "zitat_fehlt").sumOf { s[it] ?: 0 }
        val parts = buildList {
            add("${s["belegt"] ?: 0} von $total Aussagen belegt")
            s["teilweise"]?.takeIf { it > 0 }?.let { add("$it teilweise") }
            ((s["nicht_belegt"] ?: 0) + (s["widerspricht"] ?: 0)).takeIf { it > 0 }?.let { add("$it nicht belegt") }
            s["zitat_fehlt"]?.takeIf { it > 0 }?.let { add("$it ohne auffindbaren Beleg") }
        }
        val color = when {
            (s["nicht_belegt"] ?: 0) + (s["widerspricht"] ?: 0) > 0 -> BAD
            (s["teilweise"] ?: 0) + (s["zitat_fehlt"] ?: 0) > 0 -> PART
            else -> OK
        }
        Text("Belegprüfung: " + parts.joinToString(" · "), style = MaterialTheme.typography.labelLarge, color = color)
        val wt = s["wording_total"] ?: 0
        if (wt > 0) Text("Zitierte Formulierungen: ${s["wording_found"] ?: 0} von $wt wörtlich in den Artikeln gefunden", style = MaterialTheme.typography.bodySmall, color = muted)
        Text(
            "Automatisch geprüft${v.checkedAt?.let { " am " + absoluteTime(it) } ?: ""}. Tippe auf ein Prüfsiegel für das Beleg-Zitat." +
                if (v.status == "partial") " Ein Teil konnte nicht geprüft werden." else "",
            style = MaterialTheme.typography.labelSmall, color = muted,
        )
    }
}

/** Markierung für zitierte Formulierungen, die nicht wörtlich im Artikel stehen. */
fun wordingText(words: List<String>, found: List<Boolean>?): String =
    words.mapIndexed { i, w -> "„$w“" + if (found != null && found.getOrNull(i) == false) " (so nicht im Text)" else "" }.joinToString(", ")


private val KIND_LABEL = mapOf("studie" to "Studie", "umfrage" to "Umfrage", "behoerdenbericht" to "Behördenbericht", "gutachten" to "Gutachten", "sonstiges" to "Quelle")

/** Abschnitt „Zitierte Studien & Berichte“: worauf sich die Artikel berufen, mit Link zum Original und Prüf-Einstieg. */
@Composable
fun CitedStudiesSection(c: net.jandev.parallax.data.CitedStudies?, onOpenStudy: (Long) -> Unit, onCheck: (String) -> Unit) {
    val items = c?.items.orEmpty()
    if (items.isEmpty()) return
    val ctx = LocalContext.current
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Text("ZITIERTE STUDIEN & BERICHTE", style = MaterialTheme.typography.labelLarge, color = muted, modifier = Modifier.padding(top = 20.dp, bottom = 6.dp))
    items.forEach { it ->
        Column(Modifier.padding(vertical = 6.dp)) {
            Text(
                listOfNotNull(KIND_LABEL[it.kind] ?: it.kind, it.by.takeIf { b -> b.isNotBlank() && b != "nicht genannt" }, it.year?.toString()).joinToString(" · "),
                style = MaterialTheme.typography.labelMedium, color = muted,
            )
            Text(it.topic, style = MaterialTheme.typography.bodyMedium)
            val src = it.mentions.map { m -> m.source }.distinct().joinToString(", ")
            if (it.finding.isNotBlank()) Text("laut $src: ${it.finding}", style = MaterialTheme.typography.bodySmall, color = muted)
            val st = it.study
            if (st != null) {
                Text(
                    "Original: ${st.title}" + (st.year?.let { y -> " ($y)" } ?: "") + (st.evidence?.level?.let { lv -> " · Evidenzstufe $lv" } ?: ""),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.secondary,
                    modifier = Modifier.padding(top = 2.dp).clickable { st.dbId?.let(onOpenStudy) ?: st.url?.let { u -> openUrl(ctx, u) } },
                )
            } else if (it.kind == "studie") {
                Text("Originalstudie nicht eindeutig gefunden.", style = MaterialTheme.typography.labelSmall, color = muted)
            }
            Text(
                "Wiedergabe prüfen →", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.padding(top = 2.dp).clickable {
                    onCheck("Laut $src ergab ${KIND_LABEL[it.kind] ?: "eine Quelle"}${it.by.takeIf { b -> b.isNotBlank() && b != "nicht genannt" }?.let { b -> " von $b" } ?: ""} zum Thema „${it.topic}“: ${it.finding}")
                },
            )
        }
    }
    Text("Automatisch aus den Artikeltexten ermittelt; die Zuordnung zum Original prüft ein KI-Modell und lässt sie im Zweifel weg.", style = MaterialTheme.typography.labelSmall, color = muted)
}

private val SECTION_NAMES = linkedMapOf("facts" to "Fakten", "claims" to "Behauptungen", "opinions" to "Meinungen", "timeline" to "Zeitachse", "teilaussagen" to "Behauptungsprüfungen (Chat)")

/** Qualität der Analysen laut Belegprüfung: Anteil belegter Aussagen gesamt, je Abschnitt, Modell und Woche. */
@Composable
fun VerifyStatsSection(vm: AppViewModel) {
    var days by androidx.compose.runtime.saveable.rememberSaveable { androidx.compose.runtime.mutableIntStateOf(30) }
    var st by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf<net.jandev.parallax.data.VerifyStats?>(null) }
    androidx.compose.runtime.LaunchedEffect(days) { st = null; vm.verifyStats(days).onSuccess { st = it } }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(top = 10.dp)) {
        Text("Qualität der Analysen", style = MaterialTheme.typography.labelLarge)
        androidx.compose.foundation.layout.Row(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp)) {
            listOf(7, 30, 90).forEach { d -> androidx.compose.material3.FilterChip(days == d, { days = d }, label = { Text("$d Tage") }) }
        }
        val s = st ?: return@Column
        if (s.checked == 0) { Text("Noch keine geprüften Analysen im Zeitraum.", style = MaterialTheme.typography.bodySmall, color = muted); return@Column }
        fun pct(r: Double?) = r?.let { "${Math.round(it * 100)} %" } ?: "–"
        Text("${pct(s.rate)} der Aussagen belegt · ${s.checked} Aussagen aus ${s.analyses} Analysen", style = MaterialTheme.typography.bodyMedium)
        val probs = listOfNotNull(
            s.teilweise.takeIf { it > 0 }?.let { "$it teilweise" }, s.nichtBelegt.takeIf { it > 0 }?.let { "$it nicht belegt" },
            s.widerspricht.takeIf { it > 0 }?.let { "$it widersprochen" }, s.zitatFehlt.takeIf { it > 0 }?.let { "$it Zitat fehlt" },
        )
        if (probs.isNotEmpty()) Text(probs.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = muted)
        fun row(label: String, b: net.jandev.parallax.data.VerifyBucket, extra: String = "") =
            "$label: ${pct(b.rate)} belegt (${b.checked} Aussagen$extra)"
        Text("Je Abschnitt", style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.padding(top = 6.dp))
        SECTION_NAMES.forEach { (k, l) -> s.bySection[k]?.takeIf { it.checked > 0 }?.let { Text(row(l, it), style = MaterialTheme.typography.bodySmall) } }
        if (s.byModel.size > 1 || s.byModel.isNotEmpty()) {
            Text("Je Analyse-Modell", style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.padding(top = 6.dp))
            s.byModel.forEach { Text(row(modelName(it.model ?: ""), it, ", ${it.analyses} Analysen"), style = MaterialTheme.typography.bodySmall) }
        }
        if (s.byWeek.size > 1) {
            Text("Verlauf je Woche", style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.padding(top = 6.dp))
            s.byWeek.takeLast(8).forEach { Text(row(it.week ?: "", it), style = MaterialTheme.typography.bodySmall) }
        }
        Text("„Belegt“ heißt: Das Prüfmodell fand die Aussage in den verlinkten Artikeln, der Server fand das Beleg-Zitat wörtlich. Sinkende Werte deuten auf ein Problem mit Modell oder Prompt hin.",
            style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 4.dp))
    }
}

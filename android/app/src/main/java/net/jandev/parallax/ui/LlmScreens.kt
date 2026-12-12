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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.LlmSettings
import net.jandev.parallax.data.ModelInfo
import net.jandev.parallax.data.Usage
import java.util.Locale
import kotlin.math.roundToInt

val MODEL_NAMES = mapOf(
    "claude-opus-5-5" to "Claude Opus 5.5",
    "claude-sonnet-5-5" to "Claude Sonnet 5.5",
    "claude-haiku-5-5" to "Claude Haiku 5.5",
    "claude-fable-5-2" to "Claude Fable 5.2",
)

fun modelName(id: String): String = MODEL_NAMES[id] ?: id

fun euro(v: Double, digits: Int = 2): String = String.format(Locale.GERMANY, "%.${digits}f €", v)

fun usd(v: Double, digits: Int = 2): String = String.format(Locale.GERMANY, "%.${digits}f \$", v)

private fun String.toAmount(): Double? = replace(',', '.').toDoubleOrNull()

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LlmSettingsScreen(vm: AppViewModel, onBack: () -> Unit) {
    val state by vm.llm.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadLlm() }
    Scaffold(topBar = { SimpleTopBar("Modelle & Budget", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> LlmForm(vm, s.value.first, s.value.second)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun LlmForm(vm: AppViewModel, initial: LlmSettings, models: List<ModelInfo>) {
    val scope = rememberCoroutineScope()
    var cfg by remember(initial) { mutableStateOf(initial) }
    var daily by remember(initial) { mutableStateOf(initial.dailyBudgetEur.toString().replace('.', ',')) }
    var monthly by remember(initial) { mutableStateOf(initial.monthlyBudgetEur.toString().replace('.', ',')) }
    var warn by remember(initial) { mutableStateOf(initial.warnPct.toString()) }
    var topN by remember(initial) { mutableStateOf(initial.topNPerDay.toString()) }
    var minSrc by remember(initial) { mutableStateOf(initial.minSources.toString()) }
    var maxArt by remember(initial) { mutableStateOf(initial.storyMaxArticles.toString()) }
    var fromH by remember(initial) { mutableStateOf(initial.autoFromHour.toString()) }
    var toH by remember(initial) { mutableStateOf(initial.autoToHour.toString()) }
    var perRun by remember(initial) { mutableStateOf(initial.autoPerRun.toString()) }
    var minBub by remember(initial) { mutableStateOf(initial.autoMinBubbles.toString()) }
    val auto by vm.autoStatus.collectAsStateWithLifecycle()
    var credit by remember(initial) { mutableStateOf(initial.creditUsd?.let { String.format(Locale.GERMANY, "%.2f", it) } ?: "") }
    var creditWarn by remember(initial) { mutableStateOf(String.format(Locale.GERMANY, "%.2f", initial.creditWarnUsd)) }
    var status by remember { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        if (!cfg.apiKeyConfigured) {
            Notice("Auf dem Server ist kein ANTHROPIC_API_KEY gesetzt (deploy/.env). Analysen laufen erst danach; bis dahin nur Kostenschätzungen.")
        }
        Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("LLM-Analysen", style = MaterialTheme.typography.bodyLarge)
                Text("Aus: Feed, Bubbles und Blindspots laufen ohne LLM weiter", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(checked = cfg.enabled, onCheckedChange = { cfg = cfg.copy(enabled = it) })
        }

        SectionLabel("Automatische Analysen")
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Allgemeine Top-Storys", style = MaterialTheme.typography.bodyLarge)
                Text(
                    "Die relevantesten Storys, egal welches Thema. Aus: nur noch Themen-Automatik (Bibliothek → Themen) und manuelle Analysen",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Switch(checked = cfg.autoEnabled, enabled = cfg.enabled, onCheckedChange = { cfg = cfg.copy(autoEnabled = it) })
        }
        auto?.let { a ->
            val next = a.nextRunAt?.let { absoluteTime(it) }
            Text(
                "Heute ${a.doneToday} von ${a.perDay} automatisch analysiert · " +
                    (if (next != null) "nächster Lauf $next" else "kein Lauf geplant") +
                    " · ${a.candidates} Storys erfüllen gerade die Kriterien",
                style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        if (cfg.enabled) {
            Text("Zeitfenster (Uhr) und Takt", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                NumField("von", fromH, Modifier.weight(1f), decimal = false) { fromH = it }
                NumField("bis", toH, Modifier.weight(1f), decimal = false) { toH = it }
            }
            androidx.compose.foundation.layout.FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                modifier = Modifier.padding(top = 8.dp),
            ) {
                listOf(30 to "30 Min.", 60 to "1 h", 120 to "2 h", 180 to "3 h", 240 to "4 h", 360 to "6 h", 720 to "12 h").forEach { (m, l) ->
                    androidx.compose.material3.FilterChip(
                        selected = cfg.autoIntervalMin == m,
                        onClick = { cfg = cfg.copy(autoIntervalMin = m) },
                        label = { Text(l) },
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                NumField("Analysen/Tag", topN, Modifier.weight(1f), decimal = false) { topN = it }
                NumField("Max. je Lauf", perRun, Modifier.weight(1f), decimal = false) { perRun = it }
            }
            Text("Welche Storys", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                NumField("Min. Quellen", minSrc, Modifier.weight(1f), decimal = false) { minSrc = it }
                NumField("Min. Bubbles", minBub, Modifier.weight(1f), decimal = false) { minBub = it }
            }
            Text("Umfang je Analyse", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            NumField("Standard-Artikelzahl je Story-Analyse (ab 4)", maxArt, Modifier.fillMaxWidth(), decimal = false) { maxArt = it }
            Text(
                "Mehr Artikel = vollständigeres Bild, aber höhere Kosten (je Artikel ca. 1.000 Eingabe-Tokens). Ausgewählt wird je Bubble ausgewogen, neueste zuerst.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Bei deutlicher Änderung neu analysieren", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "wenn eine neue Bubble berichtet oder die Quellen um 50 % wachsen",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(checked = cfg.autoReanalyze, onCheckedChange = { cfg = cfg.copy(autoReanalyze = it) })
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Belege automatisch prüfen", style = MaterialTheme.typography.bodyMedium)
                    Text(
                        "Nach jeder Analyse sucht Haiku jede Aussage in den verlinkten Artikeln; der Server prüft, dass das Beleg-Zitat wörtlich dort steht. Ca. 1 Cent je Analyse, eigenes Tagesbudget 0,30 €.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Switch(checked = cfg.verifyEnabled != false, onCheckedChange = { cfg = cfg.copy(verifyEnabled = it) })
            }
            VerifyStatsSection(vm)
            val per = models.firstOrNull { it.id == cfg.primaryModel }?.estEurPerAnalysis
            val n = topN.toIntOrNull()
            Text(
                "Analysiert werden nur Top-Storys der letzten 36 Stunden, die die Kriterien erfüllen – die relevantesten zuerst. " +
                    "Das Tageskontingent wird gleichmäßig auf die Läufe im Zeitfenster verteilt. Manuelle Analysen zählen nicht " +
                    "zum Kontingent, aber zum Budget. Budget und Guthaben begrenzen immer zusätzlich." +
                    (if (per != null && n != null) " Volles Kontingent mit ${modelName(cfg.primaryModel)}: ca. ${euro(per * n)} pro Tag." else ""),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 8.dp),
            )
        }

        SectionLabel("Hauptmodell")
        models.forEach { m -> ModelRow(m, cfg.primaryModel == m.id) { cfg = cfg.copy(primaryModel = m.id) } }

        SectionLabel("Fallback-Modell (ab Warnschwelle)")
        models.forEach { m -> ModelRow(m, cfg.fallbackModel == m.id) { cfg = cfg.copy(fallbackModel = m.id) } }
        Row(Modifier.fillMaxWidth().clickable { cfg = cfg.copy(fallbackModel = "") }.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            RadioButton(selected = cfg.fallbackModel.isEmpty(), onClick = { cfg = cfg.copy(fallbackModel = "") })
            Text("Kein Fallback", style = MaterialTheme.typography.bodyMedium)
        }

        SectionLabel("Gründlichkeit (Effort)")
        val efforts = listOf("low" to "Niedrig", "medium" to "Mittel", "high" to "Hoch")
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            efforts.forEachIndexed { i, (key, label) ->
                SegmentedButton(
                    selected = cfg.effort == key,
                    onClick = { cfg = cfg.copy(effort = key) },
                    shape = SegmentedButtonDefaults.itemShape(i, efforts.size),
                ) { Text(label) }
            }
        }
        Text(
            "Höher = gründlicher, aber mehr Tokens und Kosten.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp),
        )

        SectionLabel("Budget")
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NumField("Tag (€)", daily, Modifier.weight(1f)) { daily = it }
            NumField("Monat (€)", monthly, Modifier.weight(1f)) { monthly = it }
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NumField("Warnung ab %", warn, Modifier.weight(1f), decimal = false) { warn = it }
        }
        val primary = models.firstOrNull { it.id == cfg.primaryModel }
        val month = monthly.toAmount()
        if (primary != null && month != null && primary.estEurPerAnalysis > 0) {
            Text(
                "Mit ${euro(month)} im Monat reicht ${modelName(primary.id)} für ca. ${(month / primary.estEurPerAnalysis).roundToInt()} Analysen.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 8.dp),
            )
        }
        Text(
            "Ab der Warnschwelle wird auf das Fallback-Modell gewechselt, bei 100 % werden keine LLM-Aufrufe mehr gestartet.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(top = 4.dp),
        )

        SectionLabel("Anthropic-Guthaben")
        Text(
            "Anthropic bietet keine Abfrage des Guthabens per API. Trage den aktuellen Stand aus der Claude Console (Billing) ein – jeder Aufruf wird davon abgezogen. Reicht das Guthaben nicht, startet keine Analyse.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NumField("Guthaben (\$)", credit, Modifier.weight(1f)) { credit = it }
            NumField("Warnung unter (\$)", creditWarn, Modifier.weight(1f)) { creditWarn = it }
        }
        initial.creditRemainingUsd?.let { rem ->
            Text(
                "Verbleibend: ${usd(rem)}" + (initial.creditSetAt?.let { " · eingetragen ${relativeTime(it)}" } ?: ""),
                style = MaterialTheme.typography.bodyMedium,
                color = if (initial.creditLow) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
                modifier = Modifier.padding(top = 8.dp),
            )
        }
        if (initial.creditExhausted) Notice("Die API meldet: Guthaben aufgebraucht. Nach dem Aufladen den neuen Stand eintragen.")

        Spacer(Modifier.height(16.dp))
        Button(
            onClick = {
                val d = daily.toAmount(); val m = monthly.toAmount()
                val w = warn.toIntOrNull(); val t = topN.toIntOrNull(); val ms = minSrc.toIntOrNull()
                val fh = fromH.toIntOrNull(); val th = toH.toIntOrNull(); val pr = perRun.toIntOrNull(); val mb = minBub.toIntOrNull()
                val ma = maxArt.toIntOrNull()
                val cr = if (credit.isBlank()) null else credit.toAmount()
                val cw = creditWarn.toAmount()
                if (d == null || m == null || w == null || t == null || ms == null || w !in 1..100 || ms < 2 || cw == null || (credit.isNotBlank() && cr == null)) {
                    status = "Bitte gültige Werte eingeben (Warnung 1–100 %, mind. 2 Quellen)"
                } else if (fh == null || th == null || fh !in 0..23 || th !in 1..24 || fh >= th) {
                    status = "Zeitfenster: volle Stunden, „von“ 0–23 vor „bis“ 1–24"
                } else if (pr == null || pr !in 1..20 || mb == null || mb !in 1..8) {
                    status = "Max. je Lauf 1–20, Min. Bubbles 1–8"
                } else if (ma == null || ma !in 4..2000) {
                    status = "Artikel je Analyse: 4–2000"
                } else {
                    scope.launch {
                        status = vm.saveLlm(
                            cfg.copy(
                                dailyBudgetEur = d, monthlyBudgetEur = m, warnPct = w, topNPerDay = t, minSources = ms, creditUsd = cr, creditWarnUsd = cw,
                                autoFromHour = fh, autoToHour = th, autoPerRun = pr, autoMinBubbles = mb, storyMaxArticles = ma,
                            ),
                        )
                        vm.refreshCreditBanner()
                    }
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Speichern") }
        status?.let { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp)) }
        Spacer(Modifier.height(32.dp))
    }
}

@Composable
private fun ModelRow(m: ModelInfo, selected: Boolean, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected = selected, onClick = onClick)
        Column(Modifier.weight(1f)) {
            Text(modelName(m.id), style = MaterialTheme.typography.bodyLarge)
            Text(
                "≈ ${euro(m.estEurPerAnalysis, 3)} je Analyse · \$${fmt(m.inputUsdMtok)} / \$${fmt(m.outputUsdMtok)} pro Mio. Tokens",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

private fun fmt(v: Double) = if (v < 1) String.format(Locale.US, "%.2f", v) else String.format(Locale.US, "%.0f", v)

@Composable
fun NumField(label: String, value: String, modifier: Modifier, decimal: Boolean = true, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis) },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = if (decimal) KeyboardType.Decimal else KeyboardType.Number),
        modifier = modifier,
    )
}

@Composable
private fun Notice(text: String, color: Color = MaterialTheme.colorScheme.error) {
    Text(
        text,
        style = MaterialTheme.typography.bodySmall,
        color = color,
        modifier = Modifier.fillMaxWidth().padding(top = 12.dp).border(1.dp, color.copy(alpha = 0.5f), RoundedCornerShape(6.dp)).padding(12.dp),
    )
}

// ---------------- Verbrauch ----------------

@Composable
fun UsageScreen(vm: AppViewModel, onBack: () -> Unit, onHistory: () -> Unit) {
    val state by vm.usage.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadUsage() }
    Scaffold(topBar = { SimpleTopBar("Verbrauch", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> UsageBody(s.value, onHistory)
            }
        }
    }
}

@Composable
private fun UsageBody(u: Usage, onHistory: () -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        androidx.compose.material3.OutlinedButton(onClick = onHistory, modifier = Modifier.fillMaxWidth().padding(top = 4.dp)) {
            Text("Kompletter Kostenverlauf")
        }
        when (u.level) {
            "blocked" -> Notice("Budget erschöpft – es werden keine LLM-Aufrufe gestartet. Basisfunktionen laufen weiter.")
            "warn" -> Notice("Warnschwelle (${u.warnPct} %) erreicht – Analysen laufen mit dem Fallback-Modell.", Color(0xFFD08A2E))
        }
        SectionLabel("Anthropic-Guthaben")
        val c = u.credit
        if (!c.configured) {
            Text("Nicht eingetragen – unter „Modelle & Budget“ den Stand aus der Console eintragen.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Row(verticalAlignment = Alignment.Bottom) {
                Text(usd(c.remainingUsd ?: 0.0), style = MaterialTheme.typography.titleLarge, color = if (c.low) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
                Text(" von ${usd(c.balanceUsd ?: 0.0)} verbleibend", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text(
                "Verbraucht seit Eintrag: ${usd(c.spentSinceUsd, 3)} · Warnung unter ${usd(c.warnUsd)}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (c.exhausted) Notice("Die API meldet: Guthaben aufgebraucht.")
            else if (c.low) Notice("Guthaben niedrig – bitte bei Anthropic aufladen und neuen Stand eintragen.", Color(0xFFD08A2E))
        }
        SectionLabel("Heute")
        BudgetBar(u.spentDayEur, u.dailyBudgetEur, u.dayPct, u.warnPct)
        Text("${u.callsToday} Aufrufe · insgesamt ${euro(u.totalDayEur, 2)}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        SectionLabel("Dieser Monat")
        BudgetBar(u.spentMonthEur, u.monthlyBudgetEur, u.monthPct, u.warnPct)
        Text(
            "Insgesamt ${euro(u.totalMonthEur, 2)}. Die Balken zählen Analysen, Dossiers und Creator; Assistent, Briefings, Themen-Einordnung und Belegprüfung haben eigene Tagesbudgets.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        if (u.daily.any { it.costEur > 0 }) {
            SectionLabel("Letzte 30 Tage")
            DailyBars(u.daily.map { it.costEur })
        }
        if (u.byModel.isNotEmpty()) {
            SectionLabel("Nach Modell (Monat)")
            u.byModel.forEach { b -> KeyValueRow(modelName(b.key), "${b.calls}× · ${euro(b.costEur, 3)}", "${b.tokensIn / 1000}k ein / ${b.tokensOut / 1000}k aus") }
        }
        if (u.byPurpose.isNotEmpty()) {
            SectionLabel("Nach Zweck (Monat)")
            u.byPurpose.forEach { b -> KeyValueRow(purposeLabel(b.key), "${b.calls}× · ${euro(b.costEur, 3)}", null) }
        }
        SectionLabel("Letzte Aufrufe")
        if (u.recent.isEmpty()) Text("Noch keine.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        u.recent.forEach { c ->
            Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                Row {
                    Text("${relativeTime(c.ts)} · ${modelName(c.model)}", style = MaterialTheme.typography.labelMedium, modifier = Modifier.weight(1f))
                    Text(statusLabel(c.status), style = MaterialTheme.typography.labelMedium, color = if (c.status == "ok") MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error)
                }
                Text(
                    buildString {
                        append(purposeLabel(c.purpose))
                        if (c.status == "ok") append(" · ${c.tokensIn} ein / ${c.tokensOut} aus · ${euro(c.costEur, 4)}")
                        c.durationMs?.let { append(String.format(Locale.GERMANY, " · %.1f s", it / 1000.0)) }
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                if (c.status != "ok" && c.detail != null) Text(c.detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        }
        Spacer(Modifier.height(32.dp))
    }
}

private fun purposeLabel(p: String) = when (p) {
    "story_analysis" -> "Story-Analyse"
    "topic_analysis" -> "Themen-Analyse"
    "dossier_update" -> "Dossier-Update"
    "story_grouping" -> "Themen-Gruppierung"
    else -> p
}

private fun statusLabel(s: String) = when (s) {
    "ok" -> "ok"
    "blocked" -> "gesperrt (Budget)"
    "dry_run" -> "nur Schätzung"
    "refused" -> "abgelehnt"
    "truncated" -> "abgeschnitten"
    else -> "Fehler"
}

@Composable
private fun BudgetBar(spent: Double, budget: Double, pct: Double, warnPct: Int) {
    val frac = (pct / 100).coerceIn(0.0, 1.0).toFloat()
    val color = when {
        pct >= 100 -> MaterialTheme.colorScheme.error
        pct >= warnPct -> Color(0xFFD08A2E)
        else -> Color(0xFF59A14F)
    }
    Row(verticalAlignment = Alignment.Bottom) {
        Text(euro(spent, 3), style = MaterialTheme.typography.titleLarge)
        Text(" von ${euro(budget)}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
        Text("${pct.roundToInt()} %", style = MaterialTheme.typography.labelLarge)
    }
    Spacer(Modifier.height(6.dp))
    Box(Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
        Box(Modifier.fillMaxWidth(frac).fillMaxHeight().background(color))
        // Markierung der Warnschwelle
        Row(Modifier.fillMaxSize()) {
            Spacer(Modifier.weight(warnPct.toFloat().coerceAtLeast(1f)))
            Box(Modifier.width(2.dp).fillMaxHeight().background(MaterialTheme.colorScheme.onSurfaceVariant))
            Spacer(Modifier.weight((100 - warnPct).toFloat().coerceAtLeast(0.01f)))
        }
    }
    Spacer(Modifier.height(4.dp))
}

@Composable
private fun DailyBars(values: List<Double>) {
    val max = values.maxOrNull()?.takeIf { it > 0 } ?: 1.0
    Row(Modifier.fillMaxWidth().height(60.dp), horizontalArrangement = Arrangement.spacedBy(2.dp), verticalAlignment = Alignment.Bottom) {
        values.forEach { v ->
            Box(
                Modifier.weight(1f).fillMaxHeight((v / max).toFloat().coerceAtLeast(0.03f))
                    .clip(RoundedCornerShape(topStart = 2.dp, topEnd = 2.dp)).background(MaterialTheme.colorScheme.secondary),
            )
        }
    }
    Text("max. ${euro(max, 3)} / Tag", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun KeyValueRow(key: String, value: String, sub: String?) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Column(Modifier.weight(1f)) {
            Text(key, style = MaterialTheme.typography.bodyMedium)
            sub?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        Text(value, style = MaterialTheme.typography.bodyMedium)
    }
}

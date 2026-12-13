package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.GroupCard
import net.jandev.parallax.data.GroupingConfig
import net.jandev.parallax.data.GroupingSettings

private const val SINGLES_PREVIEW = 3  // Einzelmeldungen je Ressort zunächst, Rest aufklappbar

// ---------------- Überblick (Startseite): Wichtigste Meldungen → Ressort → Dachthema / Einzelmeldungen ----------------

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun OverviewList(vm: AppViewModel, onOpenStory: (Long) -> Unit, onOpenGroup: (Long, String) -> Unit, onGroupingSettings: () -> Unit, onBriefings: () -> Unit = {}, onPlayer: () -> Unit = {}) {
    val state by vm.overview.collectAsStateWithLifecycle()
    val refreshing by vm.overviewRefreshing.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    val expanded = remember { mutableStateMapOf<String, Boolean>() }
    LaunchedEffect(Unit) { vm.loadOverview() }
    PullToRefreshBox(isRefreshing = refreshing, onRefresh = vm::loadOverview, modifier = Modifier.fillMaxSize()) {
        when (val s = state) {
            Load.Loading -> Box(Modifier.fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
            is Load.Err -> Column(Modifier.padding(24.dp)) {
                Text(s.message, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = vm::loadOverview) { Text("Erneut versuchen") }
            }
            is Load.Ok -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
                val o = s.value
                item {
                    Text(
                        (if (o.groupingEnabled) "Letzte 24 Stunden" else "Themen-Einordnung ist ausgeschaltet") +
                            (o.lastRunAt?.let { " · eingeordnet ${relativeTime(it)}" } ?: ""),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.fillMaxWidth().clickable(onClick = onGroupingSettings).padding(horizontal = 16.dp, vertical = 8.dp),
                    )
                }
                item(key = "briefing") { BriefingCard(vm, onOpenList = onBriefings, onPlay = onPlayer) }
                if (o.topStories.isNotEmpty()) {
                    item(key = "h_top") { SectionHeader("Wichtigste Meldungen", null) }
                    items(o.topStories, key = { "t${it.id}" }) { st ->
                        StoryRow(st, bubbles) { onOpenStory(st.id) }
                        HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                    }
                }
                o.sections.forEach { sec ->
                    item(key = "h_${sec.title}") {
                        SectionHeader(sec.title, "${sec.groups.size} Themen · ${sec.singlesTotal} Einzelmeldungen".replace("1 Themen", "1 Thema"))
                    }
                    items(sec.groups, key = { "g${it.id}" }) { g -> GroupItem(g, bubbles, onOpenStory, onOpenGroup) }
                    if (sec.singles.isNotEmpty()) {
                        val open = expanded[sec.title] == true
                        val shown = if (open) sec.singles else sec.singles.take(SINGLES_PREVIEW)
                        item(key = "sh_${sec.title}") {
                            Text(if (sec.groups.isEmpty()) "Meldungen" else "Einzelmeldungen", style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(start = 16.dp, top = 10.dp, bottom = 2.dp))
                        }
                        items(shown, key = { "s${it.id}" }) { st -> SingleRow(st) { onOpenStory(st.id) } }
                        if (sec.singles.size > SINGLES_PREVIEW) item(key = "m_${sec.title}") {
                            TextButton(onClick = { expanded[sec.title] = !open }, modifier = Modifier.padding(horizontal = 8.dp)) {
                                Text(if (open) "Weniger anzeigen" else "${sec.singlesTotal - SINGLES_PREVIEW} weitere Einzelmeldungen")
                            }
                        }
                    }
                    item(key = "d_${sec.title}") { HorizontalDivider(Modifier.padding(top = 8.dp), color = MaterialTheme.colorScheme.outline.copy(alpha = 0.4f)) }
                }
                if (o.ungrouped.isNotEmpty()) {
                    item(key = "h_ungrouped") { SectionHeader("Noch nicht eingeordnet", "${o.ungrouped.size}") }
                    items(o.ungrouped, key = { "u${it.id}" }) { st -> SingleRow(st) { onOpenStory(st.id) } }
                }
                if (o.sections.isEmpty() && o.topStories.isEmpty()) item {
                    Text("Noch keine Themen. Die Einordnung läuft automatisch, oder starte sie in den Einstellungen der Themen-Einordnung.",
                        Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(title: String, meta: String?) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title.uppercase(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary, modifier = Modifier.weight(1f))
        meta?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

/** Einzelmeldung kompakt: eine Zeile Schlagzeile + Quellen/Zeit. */
@Composable
private fun SingleRow(st: net.jandev.parallax.data.StoryCard, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(st.headline, style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        Spacer(Modifier.width(8.dp))
        Text("${st.sourceCount} Q · ${relativeTime(st.lastUpdated).removePrefix("vor ")}", style = MaterialTheme.typography.labelSmall,
            color = if (st.blindspotScore > 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** Dachthema: Karte mit den relevantesten aktuellen Storys; mit nur einer aktuellen Story wie eine normale Story-Karte. */
@Composable
private fun GroupItem(g: GroupCard, bubbles: List<Bubble>, onOpenStory: (Long) -> Unit, onOpenGroup: (Long, String) -> Unit) {
    if (g.storyCount <= 1 && g.stories.isNotEmpty()) {
        val st = g.stories.first()
        StoryRow(st, bubbles) { onOpenStory(st.id) }
        HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
        return
    }
    Card(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 5.dp).clickable { onOpenGroup(g.id, g.label) },
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.45f)),
    ) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(g.label, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Text("${g.storyCount} ›", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.secondary)
            }
            Text(
                (if (g.storyCount > g.recentCount) "${g.recentCount} neu heute · " else "${g.recentCount} Storys · ") +
                    "${g.sourceCount} Quellen · ${relativeTime(g.lastUpdated)}",
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(6.dp))
            BubbleBar(bubbles, g.coverage, emptyList(), height = 5)
            Spacer(Modifier.height(4.dp))
            g.stories.take(2).forEach { st ->
                Row(Modifier.fillMaxWidth().clickable { onOpenStory(st.id) }.padding(vertical = 4.dp)) {
                    Text("•", Modifier.width(12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(st.headline, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                }
            }
        }
    }
}

// ---------------- Themen-Index: alle Dachthemen knapp auf einen Blick ----------------

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun TopicIndex(vm: AppViewModel, onOpenGroup: (Long, String) -> Unit) {
    val state by vm.topicIndex.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadTopicIndex() }
    PullToRefreshBox(isRefreshing = false, onRefresh = { vm.loadTopicIndex() }, modifier = Modifier.fillMaxSize()) {
        when (val s = state) {
            Load.Loading -> Box(Modifier.fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
            is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
            is Load.Ok -> Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp)) {
                if (s.value.isEmpty()) Text("Noch keine Dachthemen.", Modifier.padding(vertical = 24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Alle laufenden Themen · Zahl = Storys · ● = neu in 24 h", style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 6.dp))
                s.value.forEach { sec ->
                    Text(sec.title.uppercase(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(top = 14.dp, bottom = 6.dp))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        sec.topics.forEach { t ->
                            androidx.compose.material3.AssistChip(
                                onClick = { onOpenGroup(t.id, t.label) },
                                label = {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        if (t.recentCount > 0) {
                                            Text("● ", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
                                        }
                                        Text(t.label, style = MaterialTheme.typography.labelLarge)
                                        Text("  ${t.storyCount}", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                },
                            )
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
            }
        }
    }
}

// ---------------- Themenseite ----------------

@Composable
fun GroupScreen(vm: AppViewModel, title: String, onBack: () -> Unit, onOpenStory: (Long) -> Unit, onAsk: (id: Long, title: String) -> Unit = { _, _ -> }) {
    val state by vm.group.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    Scaffold(topBar = {
        SimpleTopBar((state as? Load.Ok)?.value?.label ?: title, onBack) {
            (state as? Load.Ok)?.value?.let { g ->
                androidx.compose.material3.IconButton(onClick = { onAsk(g.id, g.label) }) { androidx.compose.material3.Icon(ChatIcon, "Fragen") }
            }
        }
    }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
                    item {
                        Text("${s.value.category} · ${s.value.stories.size} Storys · ${s.value.sourceCount} Quellen",
                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                            modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
                    }
                    items(s.value.stories, key = { it.id }) { st ->
                        StoryRow(st, bubbles) { onOpenStory(st.id) }
                        HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                    }
                }
            }
        }
    }
}

// ---------------- Einstellungen der Gruppierung ----------------

private val GROUP_INTERVALS = listOf(60 to "1 h", 120 to "2 h", 180 to "3 h", 240 to "4 h", 360 to "6 h", 720 to "12 h")

@Composable
fun GroupingSettingsScreen(vm: AppViewModel, onBack: () -> Unit) {
    val state by vm.grouping.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadGrouping() }
    Scaffold(topBar = { SimpleTopBar("Themen-Gruppierung", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> GroupingForm(vm, s.value)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun GroupingForm(vm: AppViewModel, cfg: GroupingConfig) {
    val scope = rememberCoroutineScope()
    val init = cfg.settings()
    var enabled by rememberSaveable { mutableStateOf(init.enabled) }
    var model by rememberSaveable { mutableStateOf(init.model) }
    var from by rememberSaveable { mutableStateOf(init.fromHour.toString()) }
    var to by rememberSaveable { mutableStateOf(init.toHour.toString()) }
    var interval by rememberSaveable { mutableIntStateOf(init.intervalMin) }
    var budget by rememberSaveable { mutableStateOf(init.dailyBudgetEur.toString().replace('.', ',')) }
    var maxStories by rememberSaveable { mutableStateOf(init.maxStories.toString()) }
    var minSources by rememberSaveable { mutableStateOf(init.minSources.toString()) }
    var merge by rememberSaveable { mutableStateOf(init.merge) }
    var threshold by rememberSaveable { mutableStateOf(init.mergeThreshold.toFloat()) }
    var msg by remember { mutableStateOf<String?>(null) }
    var running by remember { mutableStateOf(false) }
    val st = cfg.status
    // KI-Feinzuordnung: eigener Endpunkt, wird mit „Speichern“ zusammen gesichert
    LaunchedEffect(Unit) { vm.loadClusterJudge() }
    val judgeState by vm.clusterJudge.collectAsStateWithLifecycle()
    val judgeCfg = (judgeState as? Load.Ok)?.value
    var judgeEnabled by rememberSaveable(judgeCfg != null) { mutableStateOf(judgeCfg?.enabled ?: false) }
    var judgeModel by rememberSaveable(judgeCfg != null) { mutableStateOf(judgeCfg?.model ?: "claude-haiku-5-5") }
    var judgeBudget by rememberSaveable(judgeCfg != null) { mutableStateOf((judgeCfg?.dailyBudgetEur ?: 0.10).toString().replace('.', ',')) }

    fun input() = GroupingSettings(
        enabled, model, from.toIntOrNull()?.coerceIn(0, 23) ?: 6, to.toIntOrNull()?.coerceIn(1, 24) ?: 23, interval,
        maxStories.toIntOrNull()?.coerceIn(20, 300) ?: 150, minSources.toIntOrNull()?.coerceIn(1, 6) ?: 2,
        budget.replace(',', '.').toDoubleOrNull()?.coerceIn(0.0, 5.0) ?: 0.10, merge, threshold.toDouble(),
    )

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        Text(
            "Ein KI-Modell ordnet neue Storys übergeordneten Themen zu (z. B. „Landtagswahl Sachsen-Anhalt“) und erkennt doppelte Storys " +
                "zum selben Ereignis, die dann zusammengeführt werden. Daraus entsteht die Startseite „Überblick“. " +
                "Jeder Lauf schickt nur noch nicht eingeordnete Storys – das hält die Kosten klein.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Card(Modifier.fillMaxWidth().padding(top = 12.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
            Column(Modifier.padding(12.dp)) {
                Text("Status", style = MaterialTheme.typography.titleSmall)
                Text("${st.activeGroups} aktive Themen · ${st.pendingStories} Storys warten auf Einordnung", style = MaterialTheme.typography.bodyMedium)
                st.lastRunAt?.let { Text("Letzter Lauf ${absoluteTime(it)}: ${st.lastStatus ?: ""}", style = MaterialTheme.typography.bodySmall) }
                st.nextRunAt?.let { Text("Nächster Lauf: ${absoluteTime(it)}", style = MaterialTheme.typography.bodySmall) }
                Text(
                    "Heute ${euro(st.spentTodayEur, 3)}" + (st.costPerRunEur?.let { " · ≈ ${euro(it, 4)} je Lauf" } ?: "") +
                        " · ${st.runsPerDay} Läufe/Tag" + (st.projectedMonthEur?.let { " · ≈ ${euro(it)} im Monat" } ?: ""),
                    style = MaterialTheme.typography.bodySmall,
                )
                if (!running && st.spentTodayEur >= init.dailyBudgetEur) OverBudgetButton(
                    "Trotz Budget einordnen",
                    "Das Tagesbudget der Gruppierung ist erreicht. Trotzdem jetzt einordnen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.",
                    modifier = Modifier.padding(top = 8.dp),
                ) { running = true; vm.runGroupingNow(overrideBudget = true) }
                else OutlinedButton(
                    onClick = { running = true; vm.runGroupingNow() },
                    enabled = !running,
                    modifier = Modifier.padding(top = 8.dp),
                ) { Text(if (running) "Läuft … (Status aktualisiert sich)" else "Jetzt einordnen") }
            }
        }
        LaunchedEffect(st.lastRunAt) { running = false }

        Row(Modifier.fillMaxWidth().clickable { enabled = !enabled }.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Automatisch einordnen", style = MaterialTheme.typography.bodyLarge)
                Text("Aus: Die Startseite zeigt die bisherigen Themen, neue Storys erscheinen unter „Noch nicht eingeordnet“.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(enabled, { enabled = it })
        }
        SectionLabel("Modell")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            MODEL_NAMES.forEach { (id, n) -> FilterChip(model == id, { model = id }, label = { Text(n) }) }
        }
        Text("Haiku reicht für die Einordnung (≈ 0,5–1 Cent je Lauf); größere Modelle kosten ein Vielfaches.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

        SectionLabel("Zeitplan")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            GROUP_INTERVALS.forEach { (m, l) -> FilterChip(interval == m, { interval = m }, label = { Text("alle $l") }) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            NumField("Von (Uhr)", from, Modifier.weight(1f), decimal = false) { from = it }
            NumField("Bis (Uhr)", to, Modifier.weight(1f), decimal = false) { to = it }
        }

        SectionLabel("Budget")
        NumField("Höchstens € pro Tag (nur Gruppierung)", budget, Modifier.fillMaxWidth()) { budget = it }
        Text("Ist das Tagesbudget erreicht, ruht die Einordnung bis morgen. Es zählt getrennt vom allgemeinen Analyse-Budget; das Guthaben wird immer geprüft.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
            NumField("Max. Storys je Lauf", maxStories, Modifier.weight(1f), decimal = false) { maxStories = it }
            NumField("Mind. Quellen je Story", minSources, Modifier.weight(1f), decimal = false) { minSources = it }
        }

        SectionLabel("Dubletten")
        Row(Modifier.fillMaxWidth().clickable { merge = !merge }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Doppelte Storys zusammenführen", style = MaterialTheme.typography.bodyLarge)
                Text("Nur innerhalb desselben Themas – so werden fremde Ereignisse nie vermischt.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(merge, { merge = it })
        }
        if (merge) {
            Text("Ähnlichkeit ab ${"%.3f".format(threshold)} – " + when {
                threshold < 0.925 -> "großzügig (vermischt eher verschiedene Ereignisse)"
                threshold < 0.945 -> "ausgewogen"
                else -> "streng (nur nahezu identische Meldungen)"
            }, style = MaterialTheme.typography.bodyMedium)
            Slider(threshold, { threshold = (it * 1000).toInt() / 1000f }, valueRange = 0.90f..0.97f, steps = 13)
            Text("Nur Storys, die höchstens 24 h nacheinander begonnen haben (spätere Entwicklungen bleiben eigene Storys).",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }

        ClusterJudgeSection(vm, judgeEnabled, { judgeEnabled = it }, judgeModel, { judgeModel = it }, judgeBudget, { judgeBudget = it })

        msg?.let { Text(it, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 8.dp)) }
        Button(
            onClick = {
                scope.launch {
                    val g = vm.saveGrouping(input())
                    val j = judgeCfg?.let {
                        vm.saveClusterJudge(net.jandev.parallax.data.ClusterJudgeSettings(
                            judgeEnabled, judgeModel, judgeBudget.replace(',', '.').toDoubleOrNull()?.coerceIn(0.0, 2.0) ?: 0.10))
                    } ?: Result.success(Unit)
                    msg = g.mapCatching { j.getOrThrow() }.fold({ "Gespeichert" }, { "Fehler: ${it.message}" })
                }
            },
            modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp),
        ) { Text("Speichern") }
    }
}


/** Option „KI-Feinzuordnung“: kleine neue Storys vom Modell gegen nahe Storys prüfen lassen. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ClusterJudgeSection(
    vm: AppViewModel, enabled: Boolean, onEnabled: (Boolean) -> Unit, model: String, onModel: (String) -> Unit,
    budget: String, onBudget: (String) -> Unit,
) {
    val state by vm.clusterJudge.collectAsStateWithLifecycle()
    val cfg = (state as? Load.Ok)?.value ?: return
    val st = cfg.status
    var running by remember { mutableStateOf(false) }
    LaunchedEffect(st.lastRunAt) { running = false }

    SectionLabel("Feinere Story-Zuordnung (KI)")
    Row(Modifier.fillMaxWidth().clickable { onEnabled(!enabled) }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text("Einzelmeldungen per KI zuordnen", style = MaterialTheme.typography.bodyLarge)
            Text(
                "Die lokale Zuordnung ist streng und lässt manche Meldung zum selben Ereignis allein stehen. Ist dies an, prüft das Modell " +
                    "alle 10 Minuten kleine neue Storys gegen ähnliche und ordnet sie nur zu, wenn es sicher ist (aussichtsreichste Fälle zuerst).",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Switch(enabled, onEnabled)
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        MODEL_NAMES.forEach { (id, n) -> FilterChip(model == id, { onModel(id) }, label = { Text(n) }) }
    }
    NumField("Höchstens € pro Tag (nur diese Prüfung)", budget, Modifier.fillMaxWidth()) { onBudget(it) }
    Text(
        "Haiku: ≈ 0,2 Cent je geprüfter Story. Alle Fälle eines Tages kosten ≈ 0,30–0,40 €; mit 0,10 € werden die wahrscheinlichsten geprüft. " +
            "Das Budget verteilt sich über den Tag und zählt nicht zum allgemeinen Budget.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
    Card(Modifier.fillMaxWidth().padding(top = 8.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Column(Modifier.padding(12.dp)) {
            Text("Heute ${st.checkedToday} geprüft · ${st.mergedToday} zugeordnet · ${euro(st.spentTodayEur, 3)}" +
                (st.projectedMonthEur?.let { " · ≈ ${euro(it)} im Monat" } ?: ""), style = MaterialTheme.typography.bodySmall)
            st.lastRunAt?.let { Text("Letzter Lauf ${absoluteTime(it)}: ${st.lastStatus ?: ""}", style = MaterialTheme.typography.bodySmall) }
            val over = st.spentTodayEur >= cfg.dailyBudgetEur
            if (!running && over) OverBudgetButton(
                "Trotz Budget prüfen",
                "Das Tagesbudget der KI-Feinzuordnung ist erreicht. Trotzdem jetzt prüfen? Die Kosten werden normal verbucht.",
                modifier = Modifier.padding(top = 8.dp),
            ) { running = true; vm.runClusterJudgeNow(overrideBudget = true) }
            else OutlinedButton(onClick = { running = true; vm.runClusterJudgeNow() }, enabled = !running, modifier = Modifier.padding(top = 8.dp)) {
                Text(if (running) "Läuft … (Status aktualisiert sich)" else "Jetzt prüfen")
            }
        }
    }
}

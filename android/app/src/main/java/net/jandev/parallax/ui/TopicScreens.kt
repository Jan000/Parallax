package net.jandev.parallax.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.TopicArticle
import net.jandev.parallax.data.TopicCreateRequest
import net.jandev.parallax.data.TopicDetail
import net.jandev.parallax.data.TopicPreview
import net.jandev.parallax.data.TopicRequest

val DEPTH_LABEL = mapOf("kompakt" to "Kompakt", "standard" to "Standard", "gruendlich" to "Gründlich", "maximal" to "Maximal")

fun topicStatus(s: String) = when (s) {
    "queued" -> "wartet"
    "running" -> "läuft …"
    "done" -> "fertig"
    "blocked" -> "nicht gestartet"
    else -> "Fehler"
}

@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
fun TopicNewScreen(vm: AppViewModel, onBack: () -> Unit, onStarted: (Long) -> Unit) {
    val depths by vm.depths.collectAsStateWithLifecycle()
    val suggestions by vm.suggestions.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { vm.loadTopics(); vm.loadSuggestions(); vm.loadFavorites() }

    val draft = remember { vm.topicDraft.also { vm.topicDraft = null } }
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    var query by remember { mutableStateOf(draft?.first ?: "") }
    var days by remember { mutableStateOf(draft?.second ?: 7) }
    var depth by remember { mutableStateOf("standard") }
    var model by remember { mutableStateOf<String?>(null) }
    var preview by remember { mutableStateOf<TopicPreview?>(null) }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    fun invalidate() { preview = null; msg = null }
    fun runPreview() {
        busy = true; msg = null
        scope.launch {
            vm.previewTopic(TopicRequest(query.trim(), days, depth))
                .onSuccess { preview = it; if (model == null) model = it.defaultModel }
                .onFailure { msg = it.message }
            busy = false
        }
    }

    LaunchedEffect(Unit) { if (draft != null) runPreview() }
    Scaffold(topBar = { SimpleTopBar("Neue Themen-Analyse", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            if (suggestions.isNotEmpty()) {
                SectionLabel("Vorschläge")
                listOf("favorit" to "Meine Themen", "aktuell" to "Aktuell (7 Tage)", "dauerthema" to "Dauerthemen (30 Tage)").forEach { (kind, title) ->
                    val items = suggestions.filter { it.kind == kind }
                    if (items.isEmpty()) return@forEach
                    Text(title, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 4.dp))
                    androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        items.forEach { sg ->
                            FilterChip(
                                selected = query == sg.query && days == sg.days,
                                onClick = { query = sg.query; days = sg.days; invalidate(); runPreview() },
                                label = { Text(if (kind == "aktuell") sg.query else sg.label, maxLines = 1) },
                            )
                        }
                    }
                }
                suggestions.firstOrNull { it.query == query && it.kind == "aktuell" }?.let {
                    Text("„${it.label}“", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
                }
            }

            SectionLabel("Thema")
            OutlinedTextField(
                value = query,
                onValueChange = { query = it; invalidate() },
                label = { Text("Eigenes Thema") },
                trailingIcon = {
                    FavoriteStar(
                        active = favorites.any { it.query.equals(query.trim(), ignoreCase = true) },
                        enabled = query.trim().length >= 2,
                    ) { vm.toggleFavorite(query, days = days) }
                },
                placeholder = { Text("z. B. Wehrdienstreform, Venezuela Machado") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = { if (query.trim().length >= 2) runPreview() }),
                modifier = Modifier.fillMaxWidth(),
            )
            Text(
                "Tipp: prägnante Stichwörter (Namen, Orte, Begriffe) finden am zuverlässigsten.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp),
            )

            SectionLabel("Zeitraum")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(1 to "24 h", 7 to "7 Tage", 30 to "30 Tage", 90 to "90 Tage").forEach { (d, l) ->
                    FilterChip(selected = days == d, onClick = { days = d; invalidate() }, label = { Text(l) })
                }
            }

            SectionLabel("Umfang")
            val ds = depths.ifEmpty { DEPTH_LABEL.keys.map { net.jandev.parallax.data.TopicDepth(it, DEPTH_LABEL[it]!!, "", 0, "") } }
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                ds.forEachIndexed { i, d ->
                    SegmentedButton(selected = depth == d.key, onClick = { depth = d.key; invalidate() }, shape = SegmentedButtonDefaults.itemShape(i, ds.size)) {
                        Text(d.label, maxLines = 1)
                    }
                }
            }
            ds.firstOrNull { it.key == depth }?.description?.takeIf { it.isNotBlank() }?.let {
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
            }

            Spacer(Modifier.height(16.dp))
            OutlinedButton(onClick = { runPreview() }, enabled = query.trim().length >= 2 && !busy, modifier = Modifier.fillMaxWidth()) {
                Text(if (busy) "Suche Artikel, zähle Tokens …" else "Artikel suchen & Kosten berechnen")
            }

            preview?.let { p ->
                PreviewCard(p, vm)
                if (p.selectedArticles > 0) {
                    SectionLabel("Modell")
                    val sel = model ?: p.defaultModel
                    ModelQuotePicker(p.quotes, sel, p.defaultModel) { model = it }
                    p.creditRemainingUsd?.let {
                        Text("Restguthaben: ${usd(it)}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (p.quotes.any { !it.withinBudget }) {
                        Text(
                            "Restbudget: ${euro(p.budgetRemainingEur)}. Über dem Budget kannst du bewusst trotzdem starten – das Guthaben wird weiterhin geprüft.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    StartAnalysisButton(p.quotes.firstOrNull { it.model == sel }, p.apiKeyConfigured, busy = busy) { override ->
                        busy = true; msg = null
                        scope.launch {
                            vm.startTopic(TopicCreateRequest(p.query, p.days, p.depth, sel, override))
                                .onSuccess { onStarted(it) }
                                .onFailure { msg = it.message }
                            busy = false
                        }
                    }
                }
            }
            msg?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp)) }
            Spacer(Modifier.height(40.dp))
        }
    }
}

@Composable
private fun PreviewCard(p: TopicPreview, vm: AppViewModel) {
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    Column(
        Modifier.fillMaxWidth().padding(top = 16.dp).border(1.dp, MaterialTheme.colorScheme.outline, RoundedCornerShape(8.dp)).padding(14.dp),
    ) {
        if (p.selectedArticles == 0) {
            Text("Keine passenden Artikel im Zeitraum gefunden.", style = MaterialTheme.typography.titleMedium)
            return@Column
        }
        Text("${p.selectedArticles} Artikel aus ${p.sources} Quellen", style = MaterialTheme.typography.titleMedium)
        Text(
            "${p.foundArticles} passende Artikel gefunden" + (if (p.teaserOnly > 0) " · ${p.teaserOnly} nur als Teaser" else ""),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(8.dp))
        bubbles.forEach { b ->
            val n = p.bubbles[b.slug] ?: 0
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(vertical = 1.dp)) {
                Box(Modifier.width(10.dp).height(10.dp).background(if (n > 0) bubbleColor(b.color) else MaterialTheme.colorScheme.surfaceVariant))
                Text(" ${b.name}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                Text(if (n > 0) "$n" else "–", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

// ---------------- Ergebnis ----------------

@Composable
fun TopicDetailScreen(vm: AppViewModel, onBack: () -> Unit, onReanalyze: (String, Int) -> Unit = { _, _ -> }, onAsk: (id: Long, title: String) -> Unit = { _, _ -> }, onCreator: (Long) -> Unit = {}) {
    val state by vm.topic.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val t = (state as? Load.Ok)?.value
    Scaffold(topBar = {
        SimpleTopBar("Themen-Analyse", onBack) {
            if (t?.result != null) ListenButton { vm.listen("topic", t.id) }
            if (t?.result != null) AddToProjectButton(vm, "topic", refId = t.id)
            if (t?.result != null) androidx.compose.material3.IconButton(onClick = { onAsk(t.id, t.title ?: t.query) }) { androidx.compose.material3.Icon(ChatIcon, "Fragen") }
            if (t?.result != null) ShareMenu(t.title ?: t.query, pdf = { vm.exportPdf("/topics/${t.id}/export.pdf") }, onCreator = { onCreator(t.id) }) { level -> topicShareText(t, bubbles, level) }
            if (t != null) FavoriteStar(favorites.any { it.query.equals(t.query, ignoreCase = true) }) { vm.toggleFavorite(t.query, days = t.days) }
        }
    }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> {
                    val progress by vm.progress.collectAsStateWithLifecycle()
                    val verifying by vm.verifying.collectAsStateWithLifecycle()
                    TopicBody(s.value, bubbles, progress, vm = vm, verifying = verifying == "topic:${s.value.id}", onVerify = { vm.verify("topic", s.value.id, s.value.id) }, onFreshAction = { t ->
                        val newer = t.freshness?.newerAnalysisId
                        if (newer != null) vm.openTopic(newer) else onReanalyze(t.query, t.days)
                    }) { vm.translateThinking("topic", s.value.id) }
                }
            }
        }
    }
}

private fun JsonElement.str(k: String): String? = ((this as? JsonObject)?.get(k) as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }
private fun JsonElement.list(k: String): List<JsonElement> = ((this as? JsonObject)?.get(k) as? JsonArray)?.toList() ?: emptyList()
private fun JsonElement.ids(): List<Long> = list("article_ids").mapNotNull { it.jsonPrimitive.content.toLongOrNull() }

@Composable
private fun TopicBody(
    t: TopicDetail,
    bubbles: List<Bubble>,
    progress: net.jandev.parallax.data.LlmProgress? = null,
    verifying: Boolean = false,
    onVerify: () -> Unit = {},
    vm: AppViewModel? = null,
    onFreshAction: (TopicDetail) -> Unit = {},
    onTranslate: suspend () -> Result<String> = { Result.failure(IllegalStateException()) },
) {
    val ctx = LocalContext.current
    val arts = t.articles.associateBy { it.id }
    val bySlug = bubbles.associateBy { it.slug }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        Text(
            "${DEPTH_LABEL[t.depth] ?: t.depth} · ${modelName(t.model)} · letzte ${t.days} Tage" + (t.costEur?.let { " · ${euro(it, 3)}" } ?: ""),
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(6.dp))
        val r = t.result
        Text(r?.str("title") ?: t.query, style = MaterialTheme.typography.headlineSmall)

        if (t.status in setOf("queued", "running")) {
            Spacer(Modifier.height(8.dp))
            if (t.status == "running") AnalysisProgress(progress) else LinearProgressIndicator(Modifier.fillMaxWidth().padding(top = 8.dp))
            Text(
                if (t.status == "queued") "Wartet auf den Start …" else "Bei großem Umfang einige Minuten. Du kannst die Seite verlassen.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 6.dp),
            )
            return@Column
        }
        if (r == null) {
            Text("${topicStatus(t.status)}: ${t.error ?: ""}", color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 12.dp))
            if (vm != null && t.status == "blocked" && isBudgetBlock(t.error)) OverBudgetButton("Trotz Budget starten") { vm.retryTopicOverBudget(t) }
            return@Column
        }

        if (r["incomplete"]?.let { (it as? JsonPrimitive)?.content } == "true") {
            Text(
                t.error ?: "Unvollständig: Die Ausgabegrenze wurde erreicht.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(top = 8.dp),
            )
        }
        t.freshness?.let { f ->
            AnalysisStamp(
                label = "Themen-Analyse",
                analyzedAt = f.analyzedAt,
                model = t.model,
                basis = basisText(f.articles, f.sources, f.oldest, f.newest, f.teasers),
                newCount = f.newArticles,
                newSources = f.newSources,
                newerHint = f.newerAnalysisId?.let { "Es gibt eine neuere Analyse zu diesem Thema." },
                extra = "Suchbegriff „${t.query}“ · Zeitraum ${t.days} Tage vor der Analyse",
                actionLabel = if (f.newerAnalysisId != null) "Neuere Analyse öffnen" else "Neu analysieren …",
                onAction = { onFreshAction(t) },
            )
        }
        if (t.status == "done") VerificationSummary(t.verification, busy = verifying, onVerify = onVerify)
        val checks = t.verification?.items.orEmpty()
        val srcOf: (Long) -> Pair<String, String>? = { id -> arts[id]?.let { it.sourceName to it.url } }
        r.str("overview")?.let { SectionLabel("Überblick"); Text(it, style = MaterialTheme.typography.bodyLarge) }
        r.str("current_state")?.let { SectionLabel("Aktueller Stand"); Text(it, style = MaterialTheme.typography.bodyLarge) }
        if (t.status == "done" && vm != null) ExplainSection(vm, "topic", t.id)

        r.list("timeline").takeIf { it.isNotEmpty() }?.let { tl ->
            SectionLabel("Zeitleiste")
            if (vm != null) ShareImageLink(vm, "/topics/${t.id}/timeline.png", t.title ?: t.query)
            tl.forEachIndexed { i, e ->
                Row(Modifier.padding(vertical = 3.dp)) {
                    Text(e.str("date") ?: "", style = MaterialTheme.typography.labelMedium, modifier = Modifier.width(92.dp))
                    Column(Modifier.weight(1f)) {
                        Text(e.str("event") ?: "", style = MaterialTheme.typography.bodyMedium)
                        Links(e, arts) { openUrl(ctx, it) }
                        EvidenceBadge(checks["timeline"]?.getOrNull(i), srcOf)
                    }
                }
            }
        }
        Items("Gesicherte Fakten", r.list("facts"), arts, checks["facts"]) { openUrl(ctx, it) }
        Items("Unbestätigte Behauptungen", r.list("claims"), arts, checks["claims"]) { openUrl(ctx, it) }
        Items("Meinungen & Wertungen", r.list("opinions"), arts, checks["opinions"]) { openUrl(ctx, it) }

        r.list("bubble_views").takeIf { it.isNotEmpty() }?.let { views ->
            SectionLabel("Sicht der Bubbles")
            views.forEachIndexed { vi, v ->
                val b = bySlug[v.str("bubble")]
                Row(Modifier.fillMaxWidth().height(IntrinsicSize.Min).padding(vertical = 6.dp)) {
                    Box(Modifier.width(3.dp).fillMaxHeight().background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
                    Spacer(Modifier.width(10.dp))
                    Column {
                        Text(b?.name ?: (v.str("bubble") ?: ""), style = MaterialTheme.typography.labelLarge)
                        v.str("summary")?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
                        v.str("emphasis")?.let { Text("Betont: $it", style = MaterialTheme.typography.bodySmall) }
                        v.str("omissions")?.let { Text("Lässt weg: $it", style = MaterialTheme.typography.bodySmall) }
                        v.str("tone")?.let { Text("Ton: $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                        v.list("wording").takeIf { it.isNotEmpty() }?.let { w ->
                            Text(wordingText(w.map { it.jsonPrimitive.content }, t.verification?.wording?.getOrNull(vi)), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Links(v, arts) { openUrl(ctx, it) }
                    }
                }
            }
        }

        r.list("blindspots").takeIf { it.isNotEmpty() }?.let { bs ->
            SectionLabel("Blindspots")
            bs.forEach { b ->
                Column(Modifier.padding(vertical = 4.dp)) {
                    Text(b.str("text") ?: "", style = MaterialTheme.typography.bodyMedium)
                    val missing = b.list("missing_in").mapNotNull { bySlug[it.jsonPrimitive.content]?.name }
                    if (missing.isNotEmpty()) Text("fehlt bei: ${missing.joinToString(", ")}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.error)
                    Links(b, arts) { openUrl(ctx, it) }
                }
            }
        }
        r.list("open_questions").takeIf { it.isNotEmpty() }?.let { qs ->
            SectionLabel("Offene Fragen")
            qs.forEach { Text("– ${it.jsonPrimitive.content}", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(vertical = 2.dp)) }
        }
        r.str("missing_context")?.let { SectionLabel("Fehlender Kontext"); Text(it, style = MaterialTheme.typography.bodyMedium) }
        ThinkingSection(t.thinking, t.thinkingDe, onTranslate)

        SectionLabel("Ausgewertete Artikel (${t.articles.size})")
        t.articles.forEach { a ->
            Column(Modifier.fillMaxWidth().clickable { openUrl(ctx, a.url) }.padding(vertical = 6.dp)) {
                Text("${a.sourceName} · ${relativeTime(a.publishedAt)}", style = MaterialTheme.typography.labelMedium, color = bubbles.firstOrNull { it.id == a.bubbleId }?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.onSurfaceVariant)
                Text(a.title, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
        Text("KI-generiert – Quellen prüfen.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 16.dp))
    }
}

@Composable
private fun Items(title: String, items: List<JsonElement>, arts: Map<Long, TopicArticle>, checks: List<net.jandev.parallax.data.EvidenceCheck>? = null, open: (String) -> Unit) {
    if (items.isEmpty()) return
    SectionLabel(title)
    items.forEachIndexed { i, el ->
        Row(Modifier.padding(vertical = 4.dp)) {
            Text("–", Modifier.width(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column {
                Text(el.str("text") ?: "", style = MaterialTheme.typography.bodyMedium)
                el.str("by")?.let { Text("laut $it", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                Links(el, arts, open)
                EvidenceBadge(checks?.getOrNull(i)) { id -> arts[id]?.let { it.sourceName to it.url } }
            }
        }
    }
}

@Composable
private fun Links(el: JsonElement, arts: Map<Long, TopicArticle>, open: (String) -> Unit) {
    val list = el.ids().mapNotNull { arts[it] }.distinctBy { it.sourceName }
    if (list.isEmpty()) return
    Row(Modifier.padding(top = 2.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        list.take(5).forEach { a ->
            Text(
                a.sourceName,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.secondary,
                textDecoration = TextDecoration.Underline,
                modifier = Modifier.clickable { open(a.url) },
            )
        }
    }
}

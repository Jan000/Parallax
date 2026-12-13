package net.jandev.parallax.ui

import android.content.Context
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonPrimitive
import net.jandev.parallax.data.ArticleOut
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.StoryDetail
import net.jandev.parallax.data.StoryPreview

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun StoryScreen(vm: AppViewModel, onBack: () -> Unit, onAsk: (id: Long, title: String) -> Unit = { _, _ -> }, onListen: (Long) -> Unit = {}, onCheckClaim: (String) -> Unit = {}, onOpenStudy: (Long) -> Unit = {}, onOpenActor: (String) -> Unit = {}, onCreator: (Long) -> Unit = {}) {
    val story by vm.story.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    Scaffold(
        topBar = {
            TopAppBar(
                title = {},
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zurück") } },
                actions = {
                    (story as? Load.Ok)?.value?.let { st ->
                        ListenButton { onListen(st.id) }
                        IconButton(onClick = { onAsk(st.id, st.analysis?.neutralHeadline ?: st.headline) }) { Icon(ChatIcon, "Fragen") }
                        AddToProjectButton(vm, "story", refId = st.id)
                        ShareMenu(st.analysis?.neutralHeadline ?: st.headline, pdf = { vm.exportPdf("/stories/${st.id}/export.pdf") },
                            onCreator = if (st.analysis != null) ({ onCreator(st.id) }) else null) { level ->
                            storyShareText(st, bubbles, level)
                        }
                        IconButton(onClick = { vm.toggleSaved(st.id, st.isSaved) }) {
                            Icon(
                                if (st.isSaved) BookmarkIcon else BookmarkBorderIcon,
                                if (st.isSaved) "Gespeichert – entfernen" else "Story speichern",
                                tint = if (st.isSaved) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = story) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.align(Alignment.Center).padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> StoryBody(s.value, bubbles, vm, onCheckClaim, onOpenStudy, onOpenActor)
            }
        }
    }
}

@Composable
private fun StoryBody(s: StoryDetail, bubbles: List<Bubble>, vm: AppViewModel, onCheckClaim: (String) -> Unit = {}, onOpenStudy: (Long) -> Unit = {}, onOpenActor: (String) -> Unit = {}) {
    val ctx = LocalContext.current
    val analyzing by vm.analyzing.collectAsStateWithLifecycle()
    val bubbleById = bubbles.associateBy { it.id }
    val covById = s.coverage.associateBy { it.bubbleId }
    var transcriptFor by remember { mutableStateOf<Long?>(null) }
    val expandedBubbles = androidx.compose.runtime.saveable.rememberSaveable(s.id, saver = androidx.compose.runtime.saveable.Saver<androidx.compose.runtime.snapshots.SnapshotStateMap<Int, Boolean>, List<Int>>(
        save = { m -> m.filterValues { it }.keys.toList() },
        restore = { l -> androidx.compose.runtime.mutableStateMapOf<Int, Boolean>().apply { l.forEach { put(it, true) } } },
    )) { androidx.compose.runtime.mutableStateMapOf<Int, Boolean>() }
    transcriptFor?.let { id -> TranscriptDialog(vm, id) { transcriptFor = null } }
    // Reihenfolge wie die Bubble-Liste; unbekannte (Liste noch nicht geladen) dahinter, nach ID – nie zusammenfallen lassen
    val grouped = s.articles.groupBy { it.bubbleId }.toSortedMap(compareBy<Int>({ id -> bubbles.indexOfFirst { it.id == id }.let { i -> if (i < 0) Int.MAX_VALUE else i } }, { it }))

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        item {
            Row(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                if (s.isTop) Tag("Top", MaterialTheme.colorScheme.primary)
                if (s.blindspotScore > 0) Tag(blindspotLabel(s.blindspotSide), MaterialTheme.colorScheme.error)
                Text(
                    "${s.sourceCount} Quellen · ${s.articleCount} Artikel · ${relativeTime(s.lastUpdated)}",
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Spacer(Modifier.height(8.dp))
            Text(s.headline, style = MaterialTheme.typography.headlineSmall)
            if (s.analysis != null && s.originalTitle != null && s.originalTitle != s.headline) {
                Spacer(Modifier.height(6.dp))
                Text("Original: ${s.originalTitle}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Spacer(Modifier.height(14.dp))
            BubbleBar(bubbles, s.coverage, s.blindBubbleIds, height = 10)
            if (s.topEntities.isNotEmpty()) {
                // Akteure der Story → Profil (wer hat wann was gesagt)
                androidx.compose.foundation.layout.FlowRow(
                    Modifier.padding(top = 12.dp),
                    horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp),
                    verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp),
                ) {
                    s.topEntities.take(6).forEach { e -> CompactChip({ onOpenActor(e) }) { Text(e, style = MaterialTheme.typography.labelLarge, maxLines = 1) } }
                }
            }

            SectionLabel("Abdeckung nach Bubble")
            // Nur Bubbles mit Artikeln (und Blindspots) als Zeile, die übrigen gesammelt in einer Zeile
            val (shownB, emptyB) = bubbles.partition { covById[it.id] != null || it.id in s.blindBubbleIds }
            shownB.forEach { b -> BubbleLegendRow(b, covById[b.id], b.id in s.blindBubbleIds) }
            if (emptyB.isNotEmpty()) Text(
                "Keine Artikel aus: " + emptyB.joinToString(", ") { it.name },
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(top = 4.dp, bottom = 4.dp),
            )
            if (s.articles.any { it.alsoBubbleId != null }) Text(
                "Grenzfälle (Medien zwischen zwei Bubbles) zählen bei ihrer ersten Bubble; Einordnung änderbar unter Quellen & Medien.",
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            ShareImageLink(vm, "/stories/${s.id}/coverage.png", s.analysis?.neutralHeadline ?: s.headline)
        }

        val a = s.analysis
        if (a != null) {
            item {
                val basis = s.analysisBasis
                val outdated = (basis?.newArticles ?: 0) > 0
                AnalysisStamp(
                    label = "KI-Analyse",
                    analyzedAt = a.createdAt,
                    model = a.model,
                    basis = basis?.let { basisText(it.articles, it.sources, it.oldest, it.newest, it.teasers) } ?: "unbekannt",
                    newCount = basis?.newArticles ?: 0,
                    newSources = basis?.newSources ?: 0,
                    extra = basis?.notUsed?.takeIf { it > 0 }?.let { "$it ältere Artikel der Story flossen nicht ein (Auswahl je Bubble bzw. später zusammengeführt)." },
                )
                val verifying by vm.verifying.collectAsStateWithLifecycle()
                VerificationSummary(a.verification, busy = verifying == "story:${s.id}", onVerifyOverBudget = { vm.verify("story", s.id, a.id, true) }) { vm.verify("story", s.id, a.id) }
                // Bei veralteter Analyse den Knopf direkt hier anbieten, sonst wie bisher unten
                if (outdated) AnalyzePanel(s.id, vm, openLabel = "Mit den neuen Artikeln neu analysieren …")
                a.summary?.let {
                    SectionLabel("Zusammenfassung")
                    Text(it, style = MaterialTheme.typography.bodyLarge)
                }
                ExplainSection(vm, "story", s.id)
                val byId = s.articles.associateBy { it.id }
                val checks = a.verification?.items.orEmpty()
                JsonSection("Gesicherte Fakten", a.facts, byId, checks["facts"])
                JsonSection("Unbestätigte Behauptungen", a.claims, byId, checks["claims"], onCheck = onCheckClaim)
                JsonSection("Meinungen & Wertungen", a.opinions, byId, checks["opinions"])
                if (a.framing.isNotEmpty()) {
                    SectionLabel("Framing je Bubble")
                    a.framing.forEachIndexed { i, f -> FramingItem(f, bubbles, byId, a.verification?.wording?.getOrNull(i)) }
                }
                CitedStudiesSection(a.citedStudies, onOpenStudy, onCheckClaim)
                a.missingContext?.let {
                    SectionLabel("Fehlender Kontext")
                    Text(it, style = MaterialTheme.typography.bodyMedium)
                }
                Spacer(Modifier.height(4.dp))
                Text("KI-generiert – Quellen prüfen. Belege verweisen nur auf die ${basis?.articles ?: ""} verwendeten Artikel (unten mit ✓ markiert).",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                ThinkingSection(a.thinking, a.thinkingDe) { vm.translateThinking("story", a.id) }
                if (!outdated) AnalyzePanel(s.id, vm, openLabel = "Neu analysieren …")
            }
        } else {
            item {
                SectionLabel("Analyse")
                Text(
                    "Für diese Story liegt noch keine Fakten-/Framing-Analyse vor. Automatisch analysiert werden nur Top-Storys mit mehreren Bubbles.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                AnalyzePanel(s.id, vm, openLabel = "Analyse erstellen …")
            }
        }

        item {
            SectionLabel("Originalquellen")
            s.analysisBasis?.let { b ->
                Text(
                    "✓ = in der Analyse verwendet (${b.articles})" + if (b.newArticles > 0) " · NEU = nach der Analyse eingegangen (${b.newArticles})" else "",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        grouped.forEach { (bid, arts) ->
            val b = bubbleById[bid]
            item(key = "h$bid") {
                Text(b?.name ?: "Unbekannt", style = MaterialTheme.typography.labelLarge, color = b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.onSurface, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
                // Grenzfälle einmal je Bubble nennen: Medien, die zusätzlich einer zweiten Bubble nahestehen
                val borderline = arts.filter { it.alsoBubbleId != null }.distinctBy { it.sourceId }
                if (borderline.isNotEmpty()) Text(
                    borderline.groupBy { it.alsoBubbleId }.entries.joinToString(" · ") { (sec, list) ->
                        "${list.joinToString(", ") { it.sourceName }}: Grenzfall, auch ${bubbleById[sec]?.name ?: "andere Bubble"}"
                    },
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(bottom = 4.dp),
                )
            }
            // Lange Listen je Bubble kürzen; die übrigen per Knopf aufklappen
            val open = expandedBubbles[bid] == true || arts.size <= ARTICLES_PREVIEW + 1
            items(if (open) arts else arts.take(ARTICLES_PREVIEW), key = { it.id }) { art ->
                ArticleRow(art, b, onShowText = { transcriptFor = art.id }) {
                    if (art.mediaType != "text" && art.mediaUrl?.contains("youtube.com") == true) openMedia(ctx, art.mediaUrl) else openUrl(ctx, art.url)
                }
            }
            if (arts.size > ARTICLES_PREVIEW + 1) item(key = "more$bid") {
                androidx.compose.material3.TextButton(onClick = { expandedBubbles[bid] = !open }) {
                    Text(if (open) "Weniger anzeigen" else "${arts.size - ARTICLES_PREVIEW} weitere aus ${b?.name ?: "dieser Bubble"}")
                }
            }
        }
        item { Spacer(Modifier.height(40.dp)) }
    }
}

private const val ARTICLES_PREVIEW = 4  // Artikel je Bubble, bevor „weitere“ aufgeklappt werden muss

@Composable
@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
private fun ArticleRow(a: ArticleOut, b: Bubble?, onShowText: () -> Unit, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            // langes Drücken: Volltext/Transkript anzeigen (dort auch Teilen)
            .combinedClickable(onClick = onClick, onLongClick = onShowText)
            .padding(vertical = 8.dp),
    ) {
        Box(Modifier.width(3.dp).height(44.dp).background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
        Spacer(Modifier.width(10.dp))
        if (a.image != null && ImagePrefs.show) {
            Thumb(a.image, 72.dp, 48.dp, overlay = mediaOverlay(a.mediaType, a.durationS))
            Spacer(Modifier.width(10.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(
                buildString {
                    append(a.sourceName)
                    append(" · ")
                    append(relativeTime(a.publishedAt))
                    if (a.isTeaserOnly) append(" · nur Teaser")
                    if (a.inAnalysis) append(" · ✓ in Analyse")
                    if (a.afterAnalysis) append(" · NEU seit Analyse")
                    if (a.image == null || !ImagePrefs.show) mediaOverlay(a.mediaType, a.durationS)?.let { append(" · $it") }
                    transcriptLabel(a.transcript)?.let { append(" · $it") }
                },
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(a.title, style = MaterialTheme.typography.bodyMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
        }
    }
    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
}

private fun JsonElement.field(name: String): String? = (this as? JsonObject)?.get(name)?.let { (it as? JsonPrimitive)?.content }

private fun JsonElement.asText(): String =
    field("text") ?: field("statement") ?: field("claim") ?: (this as? JsonPrimitive)?.content ?: toString()

private fun JsonElement.articleIds(): List<Long> =
    ((this as? JsonObject)?.get("article_ids") as? kotlinx.serialization.json.JsonArray)?.mapNotNull { it.jsonPrimitive.content.toLongOrNull() } ?: emptyList()

/** Belegende Originalartikel als antippbare Quellenliste (Links stammen aus der DB, nicht vom LLM). */
@Composable
private fun SourceLinks(el: JsonElement, articles: Map<Long, ArticleOut>) {
    val ctx = LocalContext.current
    val arts = el.articleIds().mapNotNull { articles[it] }.distinctBy { it.sourceId }
    if (arts.isEmpty()) return
    Row(Modifier.padding(top = 2.dp), horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(10.dp)) {
        arts.take(5).forEach { art ->
            Text(
                art.sourceName,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.secondary,
                textDecoration = androidx.compose.ui.text.style.TextDecoration.Underline,
                modifier = Modifier.clickable { openUrl(ctx, art.url) },
            )
        }
    }
}

@Composable
private fun JsonSection(
    title: String, items: List<JsonElement>, articles: Map<Long, ArticleOut>, checks: List<net.jandev.parallax.data.EvidenceCheck>? = null,
    onCheck: ((String) -> Unit)? = null,
) {
    if (items.isEmpty()) return
    SectionLabel(title)
    items.forEachIndexed { i, el ->
        Row(Modifier.padding(vertical = 4.dp)) {
            Text("–", Modifier.width(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column {
                Text(el.asText(), style = MaterialTheme.typography.bodyMedium)
                el.field("by")?.let { Text("laut $it", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                SourceLinks(el, articles)
                EvidenceBadge(checks?.getOrNull(i)) { id -> articles[id]?.let { it.sourceName to it.url } }
                onCheck?.let { check ->
                    // Behauptung selbst prüfen lassen (Belegprüfung prüft nur die Wiedergabe, nicht den Wahrheitsgehalt)
                    Text(
                        "Wahrheitsgehalt prüfen →", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(top = 2.dp).clickable { check(el.asText() + (el.field("by")?.let { " (laut $it)" } ?: "")) },
                    )
                }
            }
        }
    }
}

@Composable
private fun FramingItem(el: JsonElement, bubbles: List<Bubble>, articles: Map<Long, ArticleOut>, wordingFound: List<Boolean>? = null) {
    val slug = el.field("bubble")
    val b = bubbles.firstOrNull { it.slug == slug || it.name == slug }
    Row(Modifier.fillMaxWidth().height(androidx.compose.foundation.layout.IntrinsicSize.Min).padding(vertical = 6.dp)) {
        Box(Modifier.width(3.dp).fillMaxHeight().background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
        Spacer(Modifier.width(10.dp))
        Column {
            Text(b?.name ?: slug ?: "", style = MaterialTheme.typography.labelLarge)
            el.field("emphasis")?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            el.field("tone")?.let { Text("Ton: $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            (el as? JsonObject)?.get("wording")?.let { w ->
                val words = runCatching { wordingText((w as kotlinx.serialization.json.JsonArray).map { it.jsonPrimitive.content }, wordingFound) }.getOrNull()
                words?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
            SourceLinks(el, articles)
        }
    }
}

fun openUrl(ctx: Context, url: String) {
    CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(ctx, Uri.parse(url))
}


/** Anzahl auszuwertender Artikel wählen; beim Loslassen wird das Kostenangebot neu berechnet. */
@Composable
private fun ArticleCountPicker(pv: StoryPreview, refreshing: Boolean, onChange: (Int) -> Unit) {
    val total = pv.articlesTotal ?: pv.articles
    val hi = total
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    if (hi <= 4) {
        Text("Alle ${pv.articles} Artikel werden ausgewertet.", style = MaterialTheme.typography.bodySmall, color = muted)
        return
    }
    var v by remember(pv.maxArticles, total) { mutableStateOf((pv.maxArticles ?: pv.articles).coerceIn(4, hi).toFloat()) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("Auszuwertende Artikel", style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
        Text("${v.toInt()} von $total", style = MaterialTheme.typography.labelLarge)
    }
    androidx.compose.material3.Slider(
        value = v,
        onValueChange = { v = it },
        onValueChangeFinished = { onChange(v.toInt()) },
        valueRange = 4f..hi.toFloat(),
    )
    Text(
        if (refreshing) "Berechne Kosten neu …"
        else "Je Bubble ausgewogen, neueste zuerst; der früheste Artikel ist immer dabei. Standard: ${pv.defaultMaxArticles ?: "–"} (KI-Einstellungen)." +
            if (total > 60) " Höchstens 60." else "",
        style = MaterialTheme.typography.bodySmall, color = muted,
    )
}


/** Aufklappbares Panel: Kostenangebot je Modell laden, Modell wählen (Standard vorausgewählt), Analyse starten. */
@Composable
private fun AnalyzePanel(storyId: Long, vm: AppViewModel, openLabel: String) {
    val preview by vm.storyPreview.collectAsStateWithLifecycle()
    val analyzing by vm.analyzing.collectAsStateWithLifecycle()
    val refreshing by vm.previewRefreshing.collectAsStateWithLifecycle()
    var selected by androidx.compose.runtime.saveable.rememberSaveable(storyId) { androidx.compose.runtime.mutableStateOf<String?>(null) }
    var chosen by androidx.compose.runtime.saveable.rememberSaveable(storyId) { androidx.compose.runtime.mutableStateOf<Int?>(null) }
    Spacer(Modifier.height(10.dp))
    when (val p = preview) {
        null -> OutlinedButton(onClick = { vm.loadStoryPreview(storyId) }) { Text(openLabel) }
        Load.Loading -> Text("Zähle Tokens und berechne Kosten …", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        is Load.Err -> Text(p.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
        is Load.Ok -> {
            val pv = p.value
            val sel = selected ?: pv.defaultModel
            ArticleCountPicker(pv, refreshing) { n -> chosen = n; vm.loadStoryPreview(storyId, n) }
            ModelQuotePicker(pv.quotes, sel, pv.defaultModel) { selected = it }
            pv.creditRemainingUsd?.let {
                Text("Restguthaben: ${usd(it)}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            StartAnalysisButton(pv.quotes.firstOrNull { it.model == sel }, pv.apiKeyConfigured, busy = analyzing?.status == "running") { override ->
                vm.analyzeStory(storyId, sel, override, chosen)
            }
        }
    }
    if (analyzing?.status == "running") {
        val progress by vm.progress.collectAsStateWithLifecycle()
        AnalysisProgress(progress)
    }
    analyzing?.takeIf { it.status != "running" && it.status != "ok" }?.let { r ->
        Text(
            when (r.status) {
                "blocked" -> "Nicht gestartet: ${r.detail}"
                "dry_run" -> "Nur Schätzung: ${r.detail}"
                "refused" -> "Vom Modell abgelehnt: ${r.detail}"
                else -> "Fehler: ${r.detail}"
            },
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.padding(top = 6.dp),
        )
        if (r.status == "blocked" && isBudgetBlock(r.detail)) OverBudgetButton("Trotz Budget starten") {
            vm.analyzeStory(storyId, selected ?: (preview as? Load.Ok)?.value?.defaultModel ?: "", true, chosen)
        }
    }
}

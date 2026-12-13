package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import net.jandev.parallax.data.UsageItem

// ---------- Icons (nicht im Icon-Kernpaket enthalten) ----------
private fun vector(name: String, path: String): ImageVector =
    ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f).addPath(addPathNodes(path), fill = SolidColor(Color.Black)).build()

val BookmarkIcon = vector("Bookmark", "M17,3H7c-1.1,0 -1.99,0.9 -1.99,2L5,21l7,-3 7,3V5c0,-1.1 -0.9,-2 -2,-2z")
val BookmarkBorderIcon = vector("BookmarkBorder", "M17,3H7c-1.1,0 -1.99,0.9 -1.99,2L5,21l7,-3 7,3V5c0,-1.1 -0.9,-2 -2,-2zM17,18l-5,-2.18L7,18V5h10v13z")
val DossierIcon = vector("Article", "M19,3H5C3.9,3 3,3.9 3,5v14c0,1.1 0.9,2 2,2h14c1.1,0 2,-0.9 2,-2V5C21,3.9 20.1,3 19,3zM14,17H7v-2h7V17zM17,13H7v-2h10V13zM17,9H7V7h10V9z")
val StarBorderIcon = vector(
    "StarBorder",
    "M22,9.24l-7.19,-0.62L12,2 9.19,8.63 2,9.24l5.46,4.73L5.82,21 12,17.27 18.18,21l-1.63,-7.03L22,9.24zM12,15.4l-3.76,2.27 1,-4.28 -3.32,-2.88 4.38,-0.38L12,6.1l1.71,4.04 4.38,0.38 -3.32,2.88 1,4.28L12,15.4z",
)
val FavoriteColor = Color(0xFFE0B04A)

/** Stern-Knopf zum Favorisieren eines Themas. */
@Composable
fun FavoriteStar(active: Boolean, enabled: Boolean = true, onToggle: () -> Unit) {
    IconButton(onClick = onToggle, enabled = enabled) {
        Icon(
            if (active) Icons.Filled.Star else StarBorderIcon,
            if (active) "Aus Favoriten entfernen" else "Thema favorisieren",
            tint = if (active) FavoriteColor else MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

private val DATE_FMT = DateTimeFormatter.ofPattern("dd.MM.yy HH:mm")
fun absoluteTime(iso: String): String =
    runCatching { OffsetDateTime.parse(iso).atZoneSameInstant(ZoneId.systemDefault()).format(DATE_FMT) }.getOrDefault(iso)

@Composable
private fun EndlessEffect(state: LazyListState, count: Int, loadMore: () -> Unit) {
    val nearEnd by remember { derivedStateOf { (state.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= state.layoutInfo.totalItemsCount - 4 } }
    LaunchedEffect(nearEnd, count) { if (nearEnd && count > 0) loadMore() }
}

// ---------- Bibliothek ----------
@Composable
fun LibraryScreen(
    vm: AppViewModel,
    onBack: () -> Unit,
    onOpenStory: (Long) -> Unit,
    onOpenTopic: (Long) -> Unit,
    onNewTopic: () -> Unit,
    onFavoriteFeed: (String) -> Unit,
    onTopicSettings: (Long) -> Unit,
    onOpenStudy: (Long) -> Unit = {},
    onOpenProject: (Long) -> Unit = {},
    onOpenVideo: (Long) -> Unit = {},
) {
    // Ohne gemerkten Tab: Projekte, falls vorhanden, sonst Analysen (statt eines leeren Tabs)
    var tab by rememberSaveable { mutableStateOf(vm.libraryTab) }
    LaunchedEffect(Unit) {
        if (tab < 0) tab = if (vm.projects().getOrNull().isNullOrEmpty()) 1 else 0
    }
    LaunchedEffect(tab) { if (tab >= 0) vm.libraryTab = tab }
    Scaffold(topBar = { SimpleTopBar("Bibliothek", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            androidx.compose.material3.ScrollableTabRow(selectedTabIndex = tab.coerceAtLeast(0), containerColor = MaterialTheme.colorScheme.background, edgePadding = 8.dp) {
                listOf("Projekte", "Analysen", "Videos", "Gemerkt", "Themen", "Studien").forEachIndexed { i, t ->
                    Tab(selected = tab == i, onClick = { tab = i }, text = { Text(t, maxLines = 1, softWrap = false) })
                }
            }
            when (tab) {
                -1 -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
                0 -> ProjectsTab(vm, onOpenProject)
                1 -> AnalysesTab(vm, onOpenStory, onOpenTopic, onNewTopic)
                2 -> VideosTab(vm, onOpenVideo)
                3 -> SavedTab(vm, onOpenStory)
                4 -> FavoritesTab(vm, onFavoriteFeed, onTopicSettings)
                else -> StudiesTab(vm, onOpenStudy)
            }
        }
    }
}

@Composable
private fun AnalysesTab(vm: AppViewModel, onOpenStory: (Long) -> Unit, onOpenTopic: (Long) -> Unit, onNewTopic: () -> Unit) {
    val st by vm.analyses.collectAsStateWithLifecycle()
    var kind by rememberSaveable { mutableStateOf("all") }
    LaunchedEffect(kind) { vm.loadAnalyses(kind) }
    val list = rememberLazyListState()
    EndlessEffect(list, st.items.size) { vm.loadAnalyses(more = true) }
    LazyColumn(state = list, modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                LazyRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(listOf("all" to "Alle", "story" to "Storys", "topic" to "Themen")) { (k, l) ->
                        FilterChip(selected = kind == k, onClick = { kind = k }, label = { Text(l) })
                    }
                }
                IconButton(onClick = onNewTopic) { Icon(Icons.Filled.Add, "Neue Themen-Analyse") }
            }
        }
        items(st.items, key = { "${it.kind}-${it.id}" }) { a ->
            Column(
                Modifier.fillMaxWidth()
                    .clickable { if (a.kind == "story") onOpenStory(a.refId) else onOpenTopic(a.refId) }
                    .padding(horizontal = 16.dp, vertical = 12.dp),
            ) {
                val failed = a.status in setOf("error", "blocked", "refused")
                Text(
                    listOfNotNull(
                        if (a.kind == "story") "Story" + (a.version?.takeIf { it > 1 }?.let { " v$it" } ?: "") else "Thema",
                        when (a.trigger) { "auto" -> "automatisch"; "topic" -> "Themen-Automatik"; else -> null },
                        absoluteTime(a.createdAt),
                        modelName(a.model),
                        a.costEur?.let { euro(it, 3) },
                        if (a.kind == "topic" && a.status != "done") topicStatus(a.status) else null,
                    ).joinToString(" · "),
                    style = MaterialTheme.typography.labelMedium,
                    color = if (failed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Text(a.title ?: "–", style = MaterialTheme.typography.titleMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
                when {
                    a.superseded -> Text("Neuere Analyse dieser Story vorhanden", style = MaterialTheme.typography.labelSmall, color = Color(0xFFD08A2E))
                    a.newArticles > 0 -> Text("Seitdem ${a.newArticles} neue Artikel", style = MaterialTheme.typography.labelSmall, color = Color(0xFFD08A2E))
                }
                a.subtitle?.takeIf { it != a.title }?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
            }
            HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
        }
        item { ListFooter(st.loading, st.error, st.end, st.items.isEmpty(), "Noch keine Analysen.") }
    }
}

@Composable
private fun SavedTab(vm: AppViewModel, onOpenStory: (Long) -> Unit) {
    val saved by vm.saved.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadSaved() }
    when (val s = saved) {
        Load.Loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
        is Load.Ok -> if (s.value.isEmpty()) {
            Text(
                "Noch nichts gespeichert. In einer Story oben rechts auf das Lesezeichen tippen.",
                Modifier.padding(24.dp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
                items(s.value, key = { it.id }) { st ->
                    StoryRow(st, bubbles) { onOpenStory(st.id) }
                    HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                }
            }
        }
    }
}

@Composable
private fun FavoritesTab(vm: AppViewModel, onFavoriteFeed: (String) -> Unit, onTopicSettings: (Long) -> Unit) {
    val favs by vm.favorites.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadFavorites() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
        item {
            Text(
                "Favorisierte Themen erscheinen im Feed unter „Meine Themen“ und als erste Vorschläge bei neuen Analysen. " +
                    "Favorisieren über den Stern bei einer Themen-Analyse. Antippen öffnet die Einstellungen – dort lässt sich " +
                    "für jedes Thema eine eigene Automatik einrichten (Story-Analysen, regelmäßiger Lagebericht).",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(16.dp),
            )
            if (favs.isNotEmpty()) {
                OutlinedButton(onClick = { onFavoriteFeed("favorites") }, modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                    Text("Alle meine Themen im Feed")
                }
                Spacer(Modifier.height(8.dp))
            }
        }
        items(favs, key = { it.id }) { f ->
            Row(
                Modifier.fillMaxWidth().clickable { onTopicSettings(f.id) }.padding(start = 16.dp, top = 8.dp, bottom = 8.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(Icons.Filled.Star, null, tint = FavoriteColor, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(f.label ?: f.query, style = MaterialTheme.typography.titleMedium)
                    Text(
                        (if (f.newStories24h > 0) "${f.newStories24h} Storys in 24 h" else "keine neuen Storys in 24 h") + " · seit ${relativeTime(f.createdAt)}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Text(
                        favoriteAutoSummary(f) ?: "keine Automatik",
                        style = MaterialTheme.typography.bodySmall,
                        color = if (f.autoStories || f.autoReport) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                TextButton(onClick = { onFavoriteFeed("favorite:${f.id}") }) { Text("Feed") }
            }
            HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
        }
        if (favs.isEmpty()) item { Text("Noch keine Favoriten.", Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

@Composable
private fun ListFooter(loading: Boolean, error: String?, end: Boolean, empty: Boolean, emptyText: String) {
    Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
        when {
            error != null -> Text(error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            loading -> CircularProgressIndicator(Modifier.width(24.dp), strokeWidth = 2.dp)
            end && empty -> Text(emptyText, color = MaterialTheme.colorScheme.onSurfaceVariant)
            end -> Text("Das war alles.", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

// ---------- Kompletter Verlauf kostenpflichtiger Aufrufe ----------
@Composable
fun HistoryScreen(vm: AppViewModel, onBack: () -> Unit, onOpenStory: (Long) -> Unit, onOpenTopic: (Long) -> Unit) {
    val st by vm.history.collectAsStateWithLifecycle()
    val totals by vm.historyTotals.collectAsStateWithLifecycle()
    var paidOnly by rememberSaveable { mutableStateOf(true) }
    LaunchedEffect(paidOnly) { vm.loadHistory(paidOnly) }
    val list = rememberLazyListState()
    EndlessEffect(list, st.items.size) { vm.loadHistory(more = true) }
    Scaffold(topBar = { SimpleTopBar("Kostenverlauf", onBack) }) { pad ->
        LazyColumn(state = list, modifier = Modifier.padding(pad).fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
            item {
                Column(Modifier.padding(horizontal = 16.dp)) {
                    totals?.let { t ->
                        Text("${euro(t.costEur, 3)}  ·  ${usd(t.costUsd, 3)}", style = MaterialTheme.typography.titleLarge)
                        Text(
                            "${t.calls} kostenpflichtige Aufrufe insgesamt · ${t.tokensIn} Tokens Eingabe · ${t.tokensOut} Ausgabe",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    Row(Modifier.padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(selected = paidOnly, onClick = { paidOnly = true }, label = { Text("Kostenpflichtig") })
                        FilterChip(selected = !paidOnly, onClick = { paidOnly = false }, label = { Text("Alle Versuche") })
                    }
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            }
            items(st.items, key = { it.id }) { u ->
                HistoryRow(u) {
                    when {
                        u.refId == null -> Unit
                        u.purpose == "story_analysis" -> onOpenStory(u.refId)
                        u.purpose == "topic_analysis" -> onOpenTopic(u.refId)
                    }
                }
                HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
            }
            item { ListFooter(st.loading, st.error, st.end, st.items.isEmpty(), "Noch keine Aufrufe.") }
        }
    }
}

private val STATUS_LABEL = mapOf(
    "ok" to "", "blocked" to "nicht gestartet", "dry_run" to "nur Schätzung", "refused" to "abgelehnt",
    "truncated" to "abgeschnitten", "error" to "Fehler",
)

@Composable
private fun HistoryRow(u: UsageItem, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(enabled = u.refId != null, onClick = onClick).padding(horizontal = 16.dp, vertical = 10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                "${absoluteTime(u.ts)} · ${u.purposeLabel}",
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            Text(
                if (u.costEur > 0) euro(u.costEur, 4) else "0 €",
                style = MaterialTheme.typography.labelLarge,
            )
        }
        u.refLabel?.let { Text(it, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis) }
        val model = modelName(u.servedModel ?: u.model) + if (u.servedModel != null && u.servedModel != u.model) " (statt ${modelName(u.model)})" else ""
        val st = STATUS_LABEL[u.status] ?: u.status
        Text(
            listOfNotNull(
                model,
                "${u.tokensIn} → ${u.tokensOut} Tokens",
                u.durationMs?.let { "${it / 1000} s" },
                st.ifBlank { null },
            ).joinToString(" · "),
            style = MaterialTheme.typography.bodySmall,
            color = if (u.status == "ok") MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error,
        )
        if (u.status != "ok") u.detail?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
    }
}

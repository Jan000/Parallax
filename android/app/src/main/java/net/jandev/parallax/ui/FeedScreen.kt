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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.Favorite
import net.jandev.parallax.data.StoryCard

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FeedScreen(
    vm: AppViewModel,
    onOpen: (Long) -> Unit,
    onSettings: () -> Unit,
    onLibrary: () -> Unit,
    onUsage: () -> Unit,
    onDossiers: () -> Unit,
    onOpenGroup: (Long, String) -> Unit,
    onGroupingSettings: () -> Unit,
    onChat: () -> Unit = {},
    onBriefings: () -> Unit = {},
    onPlayer: () -> Unit = {},
    onOpenActor: (String) -> Unit = {},
    onEgo: (String, Int) -> Unit = { _, _ -> },
    onNetworkFull: () -> Unit = {},
) {
    val tab by vm.feedTab.collectAsStateWithLifecycle()
    val credit by vm.credit.collectAsStateWithLifecycle()
    val favorites by vm.favorites.collectAsStateWithLifecycle()
    val feed by vm.feed.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    val server by vm.server.collectAsStateWithLifecycle()
    val creditWarning by vm.creditWarning.collectAsStateWithLifecycle()
    var searchOpen by remember { mutableStateOf(false) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Parallax", style = MaterialTheme.typography.headlineSmall)
                        credit?.let { (rest, low) ->
                            Text(
                                "Guthaben ${usd(rest)}",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (low) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.clickable(onClick = onUsage),
                            )
                        }
                    }
                },
                actions = {
                    IconButton(onClick = {
                        if (searchOpen && feed.query.isNotEmpty()) {
                            vm.setQuery(""); vm.refresh()
                        }
                        searchOpen = !searchOpen
                        if (searchOpen) vm.setFeedTab(2)  // Suche läuft über die Meldungsliste
                    }) { Icon(if (searchOpen) Icons.Filled.Close else Icons.Filled.Search, "Suche") }
                    IconButton(onClick = onChat) { Icon(ChatIcon, "Recherche") }
                    IconButton(onClick = onDossiers) { Icon(DossierIcon, "Dossiers") }
                    IconButton(onClick = onLibrary) { Icon(BookmarkBorderIcon, "Bibliothek") }
                    IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, "Einstellungen") }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
    ) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            if (server != null && server?.isComplete == false) {
                EmptyHint("Noch kein Server eingerichtet.", "Einstellungen öffnen", onSettings)
                return@Column
            }
            // scrollbar: vier Tabs passen bei großer Systemschrift nicht immer in eine Zeile
            androidx.compose.material3.PrimaryScrollableTabRow(selectedTabIndex = tab, containerColor = MaterialTheme.colorScheme.background, edgePadding = 8.dp) {
                androidx.compose.material3.Tab(tab == 0, { vm.setFeedTab(0); searchOpen = false }, text = { Text("Überblick") })
                androidx.compose.material3.Tab(tab == 1, { vm.setFeedTab(1); searchOpen = false }, text = { Text("Themen") })
                androidx.compose.material3.Tab(tab == 2, { vm.setFeedTab(2) }, text = { Text("Meldungen", maxLines = 1, softWrap = false) })
                androidx.compose.material3.Tab(tab == 3, { vm.setFeedTab(3); searchOpen = false }, text = { Text("Einblicke", maxLines = 1, softWrap = false) })
            }
            if (tab == 3) {
                InsightsTab(vm, onOpenGroup, onOpenActor, onEgo, onNetworkFull)
                return@Column
            }
            if (tab == 0) {
                OverviewList(vm, onOpen, onOpenGroup, onGroupingSettings, onBriefings, onPlayer)
                return@Column
            }
            if (tab == 1) {
                TopicIndex(vm, onOpenGroup)
                return@Column
            }
            if (searchOpen) {
                OutlinedTextField(
                    value = feed.query,
                    onValueChange = vm::setQuery,
                    placeholder = { Text("Stichwort, Person, Ort …") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { vm.refresh() }),
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                )
            }
            creditWarning?.let { w ->
                Text(
                    w,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.fillMaxWidth().clickable(onClick = onSettings).padding(horizontal = 16.dp, vertical = 6.dp),
                )
            }
            FilterRow(feed.filter, bubbles, favorites, vm::setFilter)
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            PullToRefreshBox(isRefreshing = feed.loading && feed.items.isEmpty(), onRefresh = vm::refresh, modifier = Modifier.fillMaxSize()) {
                StoryList(feed, bubbles, onOpen, vm::loadMore, vm::refresh)
            }
        }
    }
}

@Composable
private fun FilterRow(current: String, bubbles: List<Bubble>, favorites: List<Favorite>, onSelect: (String) -> Unit) {
    val fixed = listOf("all" to "Alle", "top" to "Top", "blindspot" to "Blindspots", "saved" to "Gespeichert") +
        (if (favorites.isNotEmpty()) listOf("favorites" to "Meine Themen") else emptyList())
    val state = rememberLazyListState()
    LazyRow(state = state, contentPadding = PaddingValues(horizontal = 16.dp, vertical = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        items(fixed) { (key, label) -> FilterChip(selected = current == key, onClick = { onSelect(key) }, label = { Text(label) }) }
        items(favorites, key = { "fav${it.id}" }) { f ->
            val key = "favorite:${f.id}"
            FilterChip(
                selected = current == key,
                onClick = { onSelect(key) },
                label = { Text(f.label ?: f.query) },
                leadingIcon = { Icon(Icons.Filled.Star, null, tint = FavoriteColor, modifier = Modifier.width(16.dp)) },
            )
        }
        items(bubbles) { b ->
            val key = "bubble:${b.slug}"
            FilterChip(selected = current == key, onClick = { onSelect(key) }, label = { Text(b.name) })
        }
    }
}

@Composable
private fun StoryList(feed: FeedState, bubbles: List<Bubble>, onOpen: (Long) -> Unit, loadMore: () -> Unit, retry: () -> Unit) {
    val listState = rememberLazyListState()
    val nearEnd by remember {
        derivedStateOf {
            val last = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            last >= listState.layoutInfo.totalItemsCount - 5
        }
    }
    LaunchedEffect(nearEnd, feed.items.size) { if (nearEnd && feed.items.isNotEmpty()) loadMore() }

    LazyColumn(state = listState, modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
        items(feed.items, key = { it.id }) { s ->
            StoryRow(s, bubbles) { onOpen(s.id) }
            HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
        }
        item {
            Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
                when {
                    feed.error != null -> Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(feed.error, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                        TextButton(onClick = retry) { Text("Erneut versuchen") }
                    }
                    feed.loading -> CircularProgressIndicator(Modifier.width(24.dp), strokeWidth = 2.dp)
                    feed.endReached && feed.items.isEmpty() -> Text("Keine Storys für diesen Filter.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    feed.endReached -> Text("Das war alles.", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
fun StoryRow(s: StoryCard, bubbles: List<Bubble>, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (s.isTop) Tag("Top", MaterialTheme.colorScheme.primary)
            if (s.blindspotScore > 0) Tag(blindspotLabel(s.blindspotSide), MaterialTheme.colorScheme.error)
            Text(
                "${relativeTime(s.lastUpdated)} · ${s.sourceCount} Quellen",
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            if (s.isSaved) Icon(BookmarkIcon, "Gespeichert", tint = MaterialTheme.colorScheme.primary, modifier = Modifier.width(16.dp))
        }
        Spacer(Modifier.height(6.dp))
        Row {
            Text(s.headline, style = MaterialTheme.typography.titleMedium, maxLines = 4, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            if (s.image != null && ImagePrefs.show) {
                Spacer(Modifier.width(12.dp))
                Thumb(s.image, 96.dp, 64.dp)
            }
        }
        Spacer(Modifier.height(10.dp))
        BubbleBar(bubbles, s.coverage, s.blindBubbleIds)
        if (s.topEntities.isNotEmpty()) {
            Spacer(Modifier.height(6.dp))
            Text(
                s.topEntities.take(4).joinToString(" · "),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
fun EmptyHint(text: String, action: String, onAction: () -> Unit) {
    Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(text, style = MaterialTheme.typography.titleMedium)
        TextButton(onClick = onAction) { Text(action) }
    }
}

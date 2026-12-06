package net.jandev.parallax.ui

import android.content.Context
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun StoryScreen(vm: AppViewModel, onBack: () -> Unit) {
    val story by vm.story.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    Scaffold(
        topBar = {
            TopAppBar(
                title = {},
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zurück") } },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
            )
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = story) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.align(Alignment.Center).padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> StoryBody(s.value, bubbles)
            }
        }
    }
}

@Composable
private fun StoryBody(s: StoryDetail, bubbles: List<Bubble>) {
    val ctx = LocalContext.current
    val bubbleById = bubbles.associateBy { it.id }
    val covById = s.coverage.associateBy { it.bubbleId }
    val grouped = s.articles.groupBy { it.bubbleId }.toSortedMap(compareBy { id -> bubbles.indexOfFirst { it.id == id } })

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

            SectionLabel("Abdeckung nach Bubble")
            bubbles.forEach { b -> BubbleLegendRow(b, covById[b.id], b.id in s.blindBubbleIds) }
        }

        val a = s.analysis
        if (a != null) {
            item {
                a.summary?.let {
                    SectionLabel("Zusammenfassung")
                    Text(it, style = MaterialTheme.typography.bodyLarge)
                }
                JsonSection("Gesicherte Fakten", a.facts)
                JsonSection("Unbestätigte Behauptungen", a.claims)
                JsonSection("Meinungen & Wertungen", a.opinions)
                if (a.framing.isNotEmpty()) {
                    SectionLabel("Framing je Bubble")
                    a.framing.forEach { FramingItem(it, bubbles) }
                }
                a.missingContext?.let {
                    SectionLabel("Fehlender Kontext")
                    Text(it, style = MaterialTheme.typography.bodyMedium)
                }
                Spacer(Modifier.height(4.dp))
                Text("Analyse: ${a.model} · ${relativeTime(a.createdAt)}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        } else {
            item {
                SectionLabel("Analyse")
                Text(
                    "Für diese Story liegt noch keine Fakten-/Framing-Analyse vor. Analysen werden nur für relevante Storys mit mehreren Bubbles erstellt.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }

        item { SectionLabel("Originalquellen") }
        grouped.forEach { (bid, arts) ->
            val b = bubbleById[bid]
            item(key = "h$bid") {
                Text(b?.name ?: "Unbekannt", style = MaterialTheme.typography.labelLarge, color = b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.onSurface, modifier = Modifier.padding(top = 12.dp, bottom = 4.dp))
            }
            items(arts, key = { it.id }) { art -> ArticleRow(art, b) { openUrl(ctx, art.url) } }
        }
        item { Spacer(Modifier.height(40.dp)) }
    }
}

@Composable
private fun ArticleRow(a: ArticleOut, b: Bubble?, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 8.dp)) {
        Box(Modifier.width(3.dp).height(44.dp).background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Text(
                buildString {
                    append(a.sourceName)
                    append(" · ")
                    append(relativeTime(a.publishedAt))
                    if (a.isTeaserOnly) append(" · nur Teaser")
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

@Composable
private fun JsonSection(title: String, items: List<JsonElement>) {
    if (items.isEmpty()) return
    SectionLabel(title)
    items.forEach { el ->
        Row(Modifier.padding(vertical = 3.dp)) {
            Text("–", Modifier.width(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column {
                Text(el.asText(), style = MaterialTheme.typography.bodyMedium)
                el.field("by")?.let { Text("laut $it", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
    }
}

@Composable
private fun FramingItem(el: JsonElement, bubbles: List<Bubble>) {
    val slug = el.field("bubble")
    val b = bubbles.firstOrNull { it.slug == slug || it.name == slug }
    Row(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
        Box(Modifier.width(3.dp).fillMaxHeight().height(48.dp).background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
        Spacer(Modifier.width(10.dp))
        Column {
            Text(b?.name ?: slug ?: "", style = MaterialTheme.typography.labelLarge)
            el.field("emphasis")?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            el.field("tone")?.let { Text("Ton: $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            (el as? JsonObject)?.get("wording")?.let { w ->
                val words = runCatching { (w as kotlinx.serialization.json.JsonArray).joinToString(", ") { "„${it.jsonPrimitive.content}“" } }.getOrNull()
                words?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
    }
}

fun openUrl(ctx: Context, url: String) {
    CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(ctx, Uri.parse(url))
}

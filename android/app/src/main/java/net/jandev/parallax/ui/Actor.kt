package net.jandev.parallax.ui

import kotlinx.coroutines.launch

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AssistChip
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import net.jandev.parallax.data.ActorProfile

/** Akteursprofil: Aussagen (wer hat wann was gesagt), Berichterstattung je Bubble, Storys, Hintergrund. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ActorScreen(
    vm: AppViewModel, name: String, onBack: () -> Unit,
    onOpenStory: (Long) -> Unit, onOpenActor: (String) -> Unit, onCheckClaim: (String) -> Unit,
    onOpenNetwork: (String, Int) -> Unit = { _, _ -> },
) {
    val ctx = LocalContext.current
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    var days by rememberSaveable(name) { mutableStateOf(30) }
    var p by remember(name) { mutableStateOf<ActorProfile?>(null) }
    var error by remember(name) { mutableStateOf<String?>(null) }
    var loading by remember(name) { mutableStateOf(true) }
    var ins by remember(name) { mutableStateOf<net.jandev.parallax.data.ActorInsights?>(null) }
    var relative by rememberSaveable { mutableStateOf(true) }
    LaunchedEffect(name, days) {
        loading = true
        // Netzwerk/Sichtbarkeit (kostenlos, schnell) parallel zum Profil laden
        launch { vm.actorInsights(name, days).onSuccess { ins = it } }
        vm.actor(name, days).onSuccess { p = it; error = null }.onFailure { error = it.message }
        loading = false
    }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Scaffold(topBar = { SimpleTopBar(name, onBack) { AddToProjectButton(vm, "actor", refText = name, title = name) } }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(7 to "7 Tage", 30 to "30 Tage", 90 to "90 Tage").forEach { (d, l) -> FilterChip(days == d, { days = d }, label = { Text(l) }) }
            }
            if (loading && p == null) Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            val a = p ?: return@Column
            if (loading) Text("Aktualisiere …", style = MaterialTheme.typography.labelSmall, color = muted)

            a.politician?.let { pol ->
                Text(listOfNotNull(pol.party, pol.born?.let { "geb. $it" }, pol.occupation).joinToString(" · "), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp))
                pol.mandates.firstOrNull()?.label?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = muted) }
                if (pol.sidejobs.isNotEmpty()) Text("${pol.sidejobs.size} gemeldete Nebentätigkeiten", style = MaterialTheme.typography.bodySmall, color = muted)
                pol.url?.let { u -> Text("Profil bei abgeordnetenwatch.de", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.secondary, modifier = Modifier.clickable { openUrl(ctx, u) }) }
            }
            a.wikipedia?.text?.takeIf { it.isNotBlank() }?.let { w ->
                Text(w.take(400) + if (w.length > 400) " …" else "", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
                a.wikipedia.url?.let { u -> Text("Wikipedia (Hintergrund)", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.secondary, modifier = Modifier.clickable { openUrl(ctx, u) }) }
            }

            SectionTitle2("Berichterstattung")
            Text("${ins?.takeIf { it.days == a.days }?.mentions ?: a.mentions} Artikel in den letzten ${a.days} Tagen", style = MaterialTheme.typography.bodyMedium)
            ShareImageLink(vm, "/actors/chart.png?name=" + android.net.Uri.encode(a.name) + "&days=${a.days}", a.name)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 4.dp)) {
                FilterChip(relative, { relative = true }, label = { Text("Anteil je Bubble") })
                FilterChip(!relative, { relative = false }, label = { Text("Artikel") })
            }
            val vis = ins?.visibility.orEmpty()
            if (relative && vis.isNotEmpty()) {
                // Relativ: Nennungen je 1.000 Artikel der Bubble – große und kleine Bubbles werden vergleichbar
                val maxR = vis.maxOf { it.per1000 }.coerceAtLeast(0.1)
                vis.forEach { v ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(v.name, style = MaterialTheme.typography.bodySmall, modifier = Modifier.width(150.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Box(Modifier.weight(1f).height(10.dp)) {
                            Box(Modifier.fillMaxWidth((v.per1000 / maxR).toFloat().coerceIn(0f, 1f)).fillMaxHeight().clip(RoundedCornerShape(3.dp))
                                .background(bubbleColor(v.color)))
                        }
                        Text(String.format(java.util.Locale.GERMAN, "%.0f ‰", v.per1000), style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.width(48.dp).padding(start = 6.dp), maxLines = 1)
                    }
                }
                Text("‰ = Artikel mit diesem Namen je 1.000 Artikel der Bubble im Zeitraum (Bubbles umfassen unterschiedlich viele Medien).",
                    style = MaterialTheme.typography.labelSmall, color = muted)
            } else {
                val max = (a.byBubble.values.maxOrNull() ?: 1).coerceAtLeast(1)
                a.byBubble.forEach { (bn, n) ->
                    val b = bubbles.firstOrNull { it.name == bn }
                    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(bn, style = MaterialTheme.typography.bodySmall, modifier = Modifier.width(150.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Box(Modifier.weight(1f).height(10.dp)) {
                            Box(Modifier.fillMaxWidth(n.toFloat() / max).fillMaxHeight().clip(RoundedCornerShape(3.dp))
                                .background(b?.let { bubbleColor(it.color) } ?: MaterialTheme.colorScheme.outline))
                        }
                        Text("$n", style = MaterialTheme.typography.labelSmall, modifier = Modifier.width(48.dp).padding(start = 6.dp))
                    }
                }
            }

            SectionTitle2("Aussagen")
            if (a.statements.isEmpty()) Text("Keine eindeutig zugeordneten Aussagen im Zeitraum.", style = MaterialTheme.typography.bodySmall, color = muted)
            a.statements.forEach { st ->
                Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                    Text(
                        listOfNotNull(if (st.kind == "direkt") "Zitat" else "sinngemäß", st.topic).joinToString(" · "),
                        style = MaterialTheme.typography.labelSmall, color = muted,
                    )
                    Text(st.text, style = MaterialTheme.typography.bodyMedium, fontStyle = if (st.kind == "direkt") FontStyle.Italic else null)
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Text(
                            "${st.source}${st.date?.let { " · " + absoluteTime(it) } ?: ""}",
                            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.secondary,
                            modifier = Modifier.clickable { st.url?.let { openUrl(ctx, it) } },
                        )
                        Text("prüfen →", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.clickable { onCheckClaim("${a.name}: ${st.text}") })
                    }
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            }
            a.note?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = muted, modifier = Modifier.padding(top = 4.dp)) }

            if (a.stories.isNotEmpty()) {
                SectionTitle2("Storys")
                a.stories.forEach { s ->
                    Text(s.title ?: "Story ${s.id}", style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.fillMaxWidth().clickable { onOpenStory(s.id) }.padding(vertical = 6.dp))
                }
            }
            val net = ins?.network
            if (net != null && net.nodes.isNotEmpty()) {
                SectionTitle2("Oft genannt mit")
                Text("${net.nodes.size} Namen aus ${net.articles} Artikeln · nahe beieinander = oft gemeinsam genannt, Linie = Stärke der Beziehung.",
                    style = MaterialTheme.typography.labelSmall, color = muted)
                NetworkPreview(net) { onOpenNetwork(a.name, days) }
                Spacer(Modifier.height(8.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    net.nodes.take(12).forEach { n ->
                        CompactChip({ onOpenActor(n.name) }) {
                            Text(n.name, style = MaterialTheme.typography.labelLarge, maxLines = 1)
                            Text("  ${n.count}", style = MaterialTheme.typography.labelMedium, color = muted)
                        }
                    }
                }
            } else if (a.related.isNotEmpty()) {
                SectionTitle2("Oft genannt mit")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    a.related.forEach { r -> CompactChip({ onOpenActor(r) }) { Text(r, style = MaterialTheme.typography.labelLarge, maxLines = 1) } }
                }
            }
            Spacer(Modifier.height(32.dp))
        }
    }
}

@Composable
private fun SectionTitle2(t: String) {
    Text(t.uppercase(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 20.dp, bottom = 6.dp))
}

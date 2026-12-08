package net.jandev.parallax.ui

import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import kotlinx.coroutines.launch
import net.jandev.parallax.data.CreatorCardIn
import net.jandev.parallax.data.CreatorChapterIn
import net.jandev.parallax.data.CreatorEditIn
import net.jandev.parallax.data.CreatorResult
import net.jandev.parallax.data.CreatorSegmentIn

/** Sprechtempo wie auf dem Server (WORDS_PER_SECOND). */
private const val WPS = 2.4f

private fun mmss(s: Double): String = "%d:%02d".format(s.toInt() / 60, s.toInt() % 60)

// ---------------------------------------------------------------- Bearbeiten

/** Eigene Fassung: Titel, Einstieg, Abschnitte, Schluss, Kartentexte und offene Punkte. Quellen-IDs bleiben erhalten. */
@Composable
fun CreatorEditor(r: CreatorResult, busy: Boolean, onCancel: () -> Unit, onSave: (CreatorEditIn) -> Unit) {
    var title by remember { mutableStateOf(r.title) }
    var hook by remember { mutableStateOf(r.hook) }
    var outro by remember { mutableStateOf(r.outro) }
    // Abschnitte mit Quellen; neue (eigene) Abschnitte haben keine Quellen – die Prüfung sucht dann im gesamten Material
    val segs = remember { mutableStateListOf(*r.segments.map { CreatorSegmentIn(it.text, it.refs, it.card, it.chapter) }.toTypedArray()) }
    val cardTexts = remember { mutableStateListOf(*r.cards.map { it.text }.toTypedArray()) }
    val cardBig = remember { mutableStateListOf(*r.cards.map { it.big }.toTypedArray()) }
    val cardStatus = remember { mutableStateListOf(*r.cards.map { it.status }.toTypedArray()) }
    val cardBy = remember { mutableStateListOf(*r.cards.map { it.by }.toTypedArray()) }
    var points by remember { mutableStateOf(r.openPoints.joinToString("\n")) }
    val chTitles = remember { mutableStateListOf(*r.chapters.map { it.title }.toTypedArray()) }
    val words = (listOf(hook, outro) + segs.map { it.text }).sumOf { t -> t.split(Regex("\\s+")).count { it.isNotBlank() } }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("$words Wörter · ca. ${(words / WPS).toInt()} s", style = MaterialTheme.typography.bodySmall, color = muted)
        OutlinedTextField(title, { title = it }, Modifier.fillMaxWidth(), label = { Text("Titel") })
        OutlinedTextField(hook, { hook = it }, Modifier.fillMaxWidth(), label = { Text("Einstieg") })
        segs.forEachIndexed { i, s ->
            // Langform: Kapiteltitel vor dem ersten Abschnitt des Kapitels (wird im Video eingeblendet)
            val ch = s.chapter
            if (ch != null && ch < chTitles.size && (i == 0 || segs[i - 1].chapter != ch)) {
                OutlinedTextField(chTitles[ch], { chTitles[ch] = it }, Modifier.fillMaxWidth().padding(top = 8.dp),
                    label = { Text("Kapitel ${ch + 1}") }, singleLine = true, textStyle = MaterialTheme.typography.titleMedium)
            }
            val refs = s.refs.mapNotNull { r.sources[it]?.name }.distinct()
            OutlinedTextField(s.text, { segs[i] = s.copy(text = it) }, Modifier.fillMaxWidth(), label = { Text("Abschnitt ${i + 1}") },
                supportingText = { Text(if (refs.isNotEmpty()) "Quellen: " + refs.joinToString(", ") else "Eigener Abschnitt – Prüfung sucht die Quelle im Material") },
                trailingIcon = {
                    androidx.compose.material3.IconButton(onClick = { segs.removeAt(i) }) {
                        androidx.compose.material3.Icon(androidx.compose.material.icons.Icons.Filled.Delete, "Abschnitt löschen")
                    }
                })
        }
        OutlinedButton(onClick = { segs.add(CreatorSegmentIn("", emptyList(), null, segs.lastOrNull()?.chapter)) }) { Text("+ Abschnitt hinzufügen") }
        OutlinedTextField(outro, { outro = it }, Modifier.fillMaxWidth(), label = { Text("Schluss") })
        SectionLabel("Kartentexte")
        r.cards.forEachIndexed { i, _ ->
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f)).padding(8.dp)) {
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("belegt", "umstritten", "unklar", "meinung").forEach { st ->
                        FilterChip(cardStatus[i] == st, { cardStatus[i] = st }, label = { Text(st) })
                    }
                }
                if (cardBig[i].isNotBlank() || r.cards[i].big.isNotBlank())
                    OutlinedTextField(cardBig[i], { cardBig[i] = it.take(40) }, Modifier.fillMaxWidth(), label = { Text("Kernzahl") }, singleLine = true)
                OutlinedTextField(cardTexts[i], { cardTexts[i] = it.take(400) }, Modifier.fillMaxWidth(), label = { Text("Karte ${i + 1}") })
                if (cardStatus[i] in setOf("umstritten", "meinung"))
                    OutlinedTextField(cardBy[i], { cardBy[i] = it }, Modifier.fillMaxWidth(), label = { Text("Wer sagt das?") }, singleLine = true)
            }
        }
        OutlinedTextField(points, { points = it }, Modifier.fillMaxWidth(), label = { Text("Was noch offen ist (je Zeile ein Punkt)") }, minLines = 2)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            androidx.compose.material3.Button(enabled = !busy, onClick = {
                onSave(CreatorEditIn(
                    title = title.trim(), hook = hook.trim(), outro = outro.trim(),
                    segments = segs.map { it.copy(text = it.text.trim()) }.filter { it.text.isNotEmpty() },
                    cards = r.cards.mapIndexed { i, c -> CreatorCardIn(cardTexts[i].trim(), cardStatus[i], cardBy[i].trim(), c.refs, cardBig[i].trim(), c.bars) }
                        .filter { it.text.isNotEmpty() },
                    openPoints = points.lines().map { it.trim().trimStart('•', '-', ' ') }.filter { it.isNotEmpty() }.take(3),
                    hashtags = r.hashtags, hookVariants = r.hookVariants, titleVariants = r.titleVariants,
                    verdictClaim = null, verdictSummary = null, videoCardsManual = null,
                    chapters = if (r.chapters.isEmpty()) null else r.chapters.mapIndexed { i, c ->
                        CreatorChapterIn(chTitles.getOrNull(i)?.trim()?.ifEmpty { null } ?: c.title, c.question)
                    },
                ))
            }) { Text(if (busy) "Speichere …" else "Speichern") }
            OutlinedButton(onClick = onCancel, enabled = !busy) { Text("Abbrechen") }
        }
        Text("Quellen bleiben je Abschnitt erhalten. Nach dem Speichern „Meine Fassung prüfen“: Auch eigene Abschnitte werden gegen die Quellen geprüft, gefundene Quellen werden zugeordnet.",
            style = MaterialTheme.typography.bodySmall, color = muted)
    }
}

/** Aktuelle Fassung als Bearbeitungs-Anfrage (für kleine Änderungen wie das Übernehmen einer Variante). */
fun editOf(r: CreatorResult) = CreatorEditIn(
    title = r.title, hook = r.hook, outro = r.outro,
    segments = r.segments.map { CreatorSegmentIn(it.text, it.refs, it.card, it.chapter) },
    cards = r.cards.map { CreatorCardIn(it.text, it.status, it.by, it.refs, it.big, it.bars) },
    openPoints = r.openPoints, hashtags = r.hashtags, hookVariants = r.hookVariants, titleVariants = r.titleVariants,
    verdictClaim = null, verdictSummary = null, videoCardsManual = null, chapters = null,
)

// ---------------------------------------------------------------- Ablaufplan

/** Zeitplan: Abschnitt, Zeit und welche Karte eingeblendet wird. */
@Composable
fun CreatorPlan(r: CreatorResult) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        r.plan.forEach { row ->
            Row(Modifier.fillMaxWidth()) {
                Text("${mmss(row.start)}–${mmss(row.end)}", style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.width(84.dp))
                Column(Modifier.weight(1f)) {
                    row.card?.let { c ->
                        Text("▶ Karte ${c + 1 + (if (r.verdict != null) 1 else 0)} einblenden: ${r.cards.getOrNull(c - 1)?.text?.take(60) ?: ""}",
                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                    }
                    Text(row.text, style = MaterialTheme.typography.bodySmall, maxLines = 2)
                }
            }
        }
        Text("Kartennummern beziehen sich auf das Carousel (Karte 1 = Titel). Zeiten geschätzt bei ruhigem Sprechtempo.",
            style = MaterialTheme.typography.bodySmall, color = muted)
    }
}

// ---------------------------------------------------------------- Plattform-Texte

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CreatorPlatformTexts(r: CreatorResult, copy: (String, String) -> Unit) {
    val p = r.platforms ?: return
    var which by remember { mutableStateOf("tiktok") }
    val options = listOf("tiktok" to "TikTok", "instagram" to "Instagram", "youtube" to "YouTube", "pinned" to "Kommentar")
    val text = when (which) { "instagram" -> p.instagram; "youtube" -> p.youtube; "pinned" -> p.pinned; else -> p.tiktok }
    val hint = when (which) {
        "youtube" -> "Mit Links (in YouTube-Beschreibungen anklickbar)."
        "pinned" -> "Kurzer Kommentar zum Anpinnen: Quellen auf einen Blick, Einladung zu Korrekturhinweisen."
        else -> "Ohne Links, denn in TikTok- und Instagram-Beschreibungen sind sie nicht anklickbar. Quellen mit Datum und Titel sind auffindbar."
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { options.forEach { (k, l) -> FilterChip(which == k, { which = k }, label = { Text(l) }) } }
    Text("$hint ${text.length} Zeichen.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    SelectionContainer { Text(text, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 6.dp)) }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { copy(options.first { it.first == which }.second, text) }) { Text("Kopieren") }
        TextButton(onClick = { copy("Hashtags", r.hashtags.joinToString(" ") { "#" + it.trimStart('#') }) }) { Text("Nur Hashtags") }
    }
}

// ---------------------------------------------------------------- Teleprompter

/**
 * Vollbild-Teleprompter: großer Text, läuft im Sprechtempo (einstellbar), Tippen startet/hält an.
 * Kartenwechsel erscheinen als Hinweis zwischen den Abschnitten. Der Bildschirm bleibt an.
 */
@Composable
fun Teleprompter(r: CreatorResult, onClose: () -> Unit) {
    val view = LocalView.current
    androidx.compose.runtime.DisposableEffect(Unit) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
    var running by remember { mutableStateOf(false) }
    var speed by remember { mutableFloatStateOf(1f) }
    var size by remember { mutableFloatStateOf(34f) }
    var mirror by remember { mutableStateOf(false) }
    val scroll = rememberScrollState()
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    val words = r.words.coerceAtLeast(1)
    var textHeight by remember { mutableIntStateOf(0) }
    // Läuft: eigener Bildlauf je Frame (unabhängig von der System-Animationsskalierung, die auf manchen Geräten 0 ist).
    // Tempo: Texthöhe in der Zeit, die alle Wörter beim gewählten Sprechtempo brauchen.
    LaunchedEffect(running, speed) {
        if (!running) return@LaunchedEffect
        var last = withFrameNanos { it }
        var carry = 0f
        while (scroll.value < scroll.maxValue) {
            val now = withFrameNanos { it }
            val pxPerSec = textHeight.coerceAtLeast(1) / (words / (WPS * speed))
            carry += pxPerSec * (now - last) / 1e9f
            last = now
            if (carry >= 1f) { val step = carry.toInt(); scroll.scrollBy(step.toFloat()); carry -= step }
        }
        running = false
    }
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            Column(
                Modifier.fillMaxSize().verticalScroll(scroll).clickable { running = !running }.padding(horizontal = 24.dp)
                    .graphicsLayer { if (mirror) scaleX = -1f },
            ) {
                Spacer(Modifier.height(260.dp))
                Column(Modifier.onSizeChanged { textHeight = it.height }) {
                val parts = buildList {
                    if (r.hook.isNotBlank()) add(null to r.hook)
                    r.segments.forEach { add(it.card to it.text) }
                    if (r.outro.isNotBlank()) add(null to r.outro)
                }
                parts.forEach { (card, text) ->
                    card?.let {
                        Text("▶ Karte einblenden: ${r.cards.getOrNull(it - 1)?.text?.take(50) ?: it}", color = Color(0xFFE0A23A),
                            fontSize = (size * 0.5f).sp, modifier = Modifier.padding(bottom = 6.dp))
                    }
                    Text(text, color = Color.White, fontSize = size.sp, lineHeight = (size * 1.3f).sp, fontWeight = FontWeight.Medium,
                        modifier = Modifier.padding(bottom = 28.dp))
                }
                }
                Spacer(Modifier.height(600.dp))
            }
            // Lesemarke
            Box(Modifier.fillMaxWidth().padding(top = 250.dp).height(2.dp).background(Color(0x55E0A23A)))
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(Color(0xFF111111)).padding(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Tempo ${"%.1f".format(speed)}×", color = Color.White, modifier = Modifier.width(90.dp))
                    Slider(speed, { speed = it; running = false }, valueRange = 0.6f..1.6f, modifier = Modifier.weight(1f))
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Schrift", color = Color.White, modifier = Modifier.width(90.dp))
                    Slider(size, { size = it }, valueRange = 22f..56f, modifier = Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    androidx.compose.material3.Button(onClick = { running = !running }) { Text(if (running) "Pause" else "Start") }
                    OutlinedButton(onClick = { running = false; scope.launch { scroll.scrollTo(0) } }) { Text("Anfang", color = Color.White) }
                    FilterChip(mirror, { mirror = !mirror }, label = { Text("Spiegeln", color = Color.White) })
                    Spacer(Modifier.weight(1f))
                    androidx.compose.material3.IconButton(onClick = onClose) {
                        androidx.compose.material3.Icon(androidx.compose.material.icons.Icons.Default.Close, "Schließen", tint = Color.White)
                    }
                }
                Text("Tippen auf den Text startet oder hält an. ca. ${(words / (WPS * speed)).toInt()} s", color = Color(0xFFAAAAAA),
                    style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

// ---------------------------------------------------------------- Meine Videos

private val KIND_LABEL = mapOf("story" to "Story", "topic" to "Themen-Analyse", "chat" to "Recherche", "project" to "Projekt")

/** Bibliothek → Videos: alle Creator-Ergebnisse mit Status, Belegprüfung und Überholungs-Hinweis. */
@Composable
fun VideosTab(vm: AppViewModel, onOpen: (Long) -> Unit) {
    var list by remember { mutableStateOf<List<net.jandev.parallax.data.CreatorSummary>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var filter by remember { mutableStateOf("all") }
    LaunchedEffect(Unit) { vm.creatorOverview().onSuccess { list = it }.onFailure { error = it.message } }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("all" to "Alle", "draft" to "Entwürfe", "published" to "Veröffentlicht").forEach { (k, l) ->
                FilterChip(filter == k, { filter = k }, label = { Text(l) })
            }
        }
        val items = list?.filter { filter == "all" || it.status == filter }
        when {
            error != null -> Text(error!!, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
            items == null -> androidx.compose.material3.CircularProgressIndicator(Modifier.padding(24.dp))
            items.isEmpty() -> Text(
                "Noch keine Videos. „Für Video aufbereiten“ gibt es im Teilen-Menü von Story, Themen-Analyse und Recherche sowie in Projekten.",
                Modifier.padding(24.dp), color = muted,
            )
            else -> androidx.compose.foundation.lazy.LazyColumn(Modifier.fillMaxSize()) {
                items(items.size) { i ->
                    val v = items[i]
                    Column(Modifier.fillMaxWidth().clickable { onOpen(v.id) }.padding(horizontal = 16.dp, vertical = 12.dp)) {
                        Text(v.title.ifBlank { "Ohne Titel" }, style = MaterialTheme.typography.titleSmall)
                        val parts = listOfNotNull(
                            if (v.status == "published") "Veröffentlicht" + (v.publishedAt?.let { " " + relativeTime(it) } ?: "") else "Entwurf",
                            KIND_LABEL[v.kind], "${v.secondsEst} s", "${v.cards} Karten", v.verdict?.let { "Einordnung: $it" },
                            v.createdAt?.let { relativeTime(it) },
                        )
                        Text(parts.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = muted)
                        if (v.outdated > 0) Text("⚠ ${v.outdated} Aussage(n) durch neuere Analyse überholt", style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
                        else if (v.check == "stale") Text("Fassung geändert – noch nicht erneut geprüft", style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
                        else if (v.problems > 0) Text("${v.problems} Stelle(n) nicht voll belegt", style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
                    }
                    androidx.compose.material3.HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                }
            }
        }
    }
}

/** Ein bestimmtes Ergebnis öffnen (aus „Meine Videos“ oder einer Benachrichtigung). */
@Composable
fun CreatorOutScreen(vm: AppViewModel, outId: Long, onBack: () -> Unit) {
    var o by remember { mutableStateOf<net.jandev.parallax.data.CreatorOut?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(outId) { vm.creatorGet(outId).onSuccess { o = it }.onFailure { error = it.message } }
    val x = o
    if (x == null) {
        androidx.compose.material3.Scaffold(topBar = { SimpleTopBar("Für Video aufbereiten", onBack) }) { pad ->
            Box(Modifier.padding(pad).fillMaxSize()) {
                if (error != null) Text(error!!, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                else androidx.compose.material3.CircularProgressIndicator(Modifier.align(Alignment.Center))
            }
        }
    } else CreatorScreen(vm, x.kind, x.refId, onBack, initial = x)
}

package net.jandev.parallax.ui

import android.widget.Toast
import androidx.annotation.OptIn
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.media3.common.MediaItem
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import coil3.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import net.jandev.parallax.data.CreatorBar
import net.jandev.parallax.data.CreatorCardIn
import net.jandev.parallax.data.CreatorEditIn
import net.jandev.parallax.data.CreatorOut
import net.jandev.parallax.data.CreatorResult
import net.jandev.parallax.data.CreatorBeat
import net.jandev.parallax.data.CreatorItem
import net.jandev.parallax.data.CreatorScenes
import net.jandev.parallax.data.CreatorStoryboard
import net.jandev.parallax.data.CreatorSegmentIn
import net.jandev.parallax.data.CreatorVideo
import net.jandev.parallax.data.ServerAuth
import java.io.File

private val VOICE_NAME = mapOf("thorsten" to "Thorsten", "kerstin" to "Kerstin")
private val VIDEO_FORMATS = listOf("9x16" to "9:16", "4x5" to "4:5", "1x1" to "1:1", "16x9" to "16:9")
private val VIDEO_HINT = mapOf(
    "9x16" to "TikTok, Reels, Shorts – Text außerhalb der Bedienelemente",
    "4x5" to "Instagram-Feed",
    "1x1" to "Quadratisch, z. B. für Feeds und Messenger",
    "16x9" to "YouTube, Präsentationen",
)

private val sbOnce = mutableMapOf<Long, Boolean>()  // Storyboard vorhanden → beim ersten Öffnen „KI-Storyboard“ vorwählen

private fun ratioOf(fmt: String) = when (fmt) { "4x5" -> 4f / 5f; "1x1" -> 1f; "16x9" -> 16f / 9f; else -> 9f / 16f }

/**
 * Animiertes Video aus Skript und Faktenkarten: wird lokal auf dem Server gerendert (Skia + Piper-Stimme), je Format
 * einzeln. Fortschritt per Abfrage, danach Wiedergabe mit Media3 (Suchleiste, Vollbild) und Teilen als MP4.
 */
@kotlin.OptIn(ExperimentalLayoutApi::class)
@Composable
fun CreatorVideoSection(vm: AppViewModel, o: CreatorOut, r: CreatorResult, voiceName: String, onChanged: (CreatorOut) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    var fmt by rememberSaveable { mutableStateOf("9x16") }
    var states by remember(o.id) { mutableStateOf<Map<String, CreatorVideo>?>(null) }
    var withVoice by rememberSaveable { mutableStateOf(true) }
    var file by remember(o.id, fmt) { mutableStateOf<File?>(null) }
    var loading by remember { mutableStateOf(false) }
    var scriptOpen by remember { mutableStateOf(false) }
    var story by rememberSaveable { mutableStateOf(false) }
    var sb by remember(o.id) { mutableStateOf<CreatorStoryboard?>(null) }
    var sbBusy by remember { mutableStateOf(false) }
    var sbError by remember { mutableStateOf<String?>(null) }
    var showDropped by remember { mutableStateOf(false) }
    LaunchedEffect(o.id, r.editedAt) { vm.creatorStoryboard(o.id).onSuccess { sb = it; if (it.beats.isNotEmpty() && sbOnce[o.id] == null) { story = true; sbOnce[o.id] = true } } }
    fun makeStoryboard(override: Boolean) = scope.launch {
        sbBusy = true; sbError = null
        vm.creatorStoryboardMake(o.id, null, override).onSuccess { sb = it; vm.creatorGet(o.id).onSuccess(onChanged) }.onFailure { sbError = it.message }
        sbBusy = false
    }
    val anyBusy = states?.values?.any { it.status == "queued" || it.status == "running" } == true

    suspend fun reload() { vm.creatorVideo(o.id).onSuccess { v -> states = v.formats.associateBy { it.format } } }
    LaunchedEffect(o.id, r.editedAt) { reload() }
    LaunchedEffect(o.id, anyBusy) {
        while (anyBusy) {
            delay(2000)
            reload()
            if (states?.values?.none { it.status == "queued" || it.status == "running" } == true) break
        }
    }
    fun render() = scope.launch {
        file = null
        vm.creatorVideoRender(o.id, withVoice, fmt, story && sb?.beats?.isNotEmpty() == true).onSuccess { v -> states = (states ?: emptyMap()) + (fmt to v) }
            .onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
    }
    fun withFile(action: (File) -> Unit) = scope.launch {
        val v = states?.get(fmt) ?: return@launch
        file?.let { return@launch action(it) }
        loading = true
        vm.creatorVideoFile(ctx, o.id, fmt, v.hash ?: v.finished?.filter(Char::isDigit) ?: "x")
            .onSuccess { file = it; action(it) }
            .onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
        loading = false
    }

    if (scriptOpen) VideoScriptEditor(vm, o, r, fmt, story && sb?.beats?.isNotEmpty() == true, sb, onClose = { scriptOpen = false },
        onSaved = onChanged, onStoryboard = { sb = it })

    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        VIDEO_FORMATS.forEach { (k, l) ->
            val st = states?.get(k)?.status
            FilterChip(fmt == k, { fmt = k }, label = { Text(l + when (st) { "done" -> " ✓"; "queued", "running" -> " …"; else -> "" }) })
        }
    }
    Text(VIDEO_HINT[fmt] ?: "", style = MaterialTheme.typography.bodySmall, color = muted)
    Text("Gestaltung", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 6.dp))
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(!story, { story = false }, label = { Text("Klassisch") })
        FilterChip(story, { story = true }, label = { Text("KI-Storyboard") })
    }
    if (story) {
        val b = sb
        if (b == null || b.beats.isEmpty()) {
            Text("Die KI legt passend zum Skript Grafiken fest – Verläufe, Anteile, Sitzverteilung, Karten, Zeitachsen, Zitate, Schlagzeilen – " +
                "mit Übergängen alle paar Sekunden. Jeder Wert wird gegen das Material geprüft, Erfundenes fällt weg. Kosten etwa 2–5 Cent.",
                style = MaterialTheme.typography.bodySmall, color = muted)
            Button(enabled = !sbBusy, onClick = { makeStoryboard(false) }) { Text(if (sbBusy) "KI plant das Video … (bis 1 Min.)" else "Storyboard erstellen") }
        } else {
            Text(listOfNotNull("${b.beats.size} Bausteine", b.dropped.size.takeIf { it > 0 }?.let { "$it verworfen" },
                b.costEur?.let { "%.1f Cent".format(it * 100) }, b.beats.count { it.check?.verdict in setOf("nicht_belegt", "widerspricht") }
                    .takeIf { it > 0 }?.let { "$it nicht belegt (ausgelassen)" }).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = muted)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(enabled = !sbBusy, onClick = { makeStoryboard(false) }) { Text(if (sbBusy) "Plane …" else "Neu planen") }
                if (b.dropped.isNotEmpty()) TextButton(onClick = { showDropped = !showDropped }) { Text(if (showDropped) "Weniger" else "Verworfene") }
                TextButton(onClick = { scope.launch { vm.creatorStoryboardDelete(o.id).onSuccess { sb = null; story = false } } }) { Text("Entfernen") }
            }
            if (showDropped) b.dropped.forEach { d ->
                Text("• ${b.labels[d.block] ?: d.block} (${d.part}): ${d.reason}", style = MaterialTheme.typography.bodySmall, color = muted)
            }
        }
        sbError?.let { e ->
            Text(e, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            if (isBudgetBlock(e) && !sbBusy) OverBudgetButton("Trotz Budget planen") { makeStoryboard(true) }
        }
    }
    OutlinedButton(onClick = { scriptOpen = true }, modifier = Modifier.padding(vertical = 4.dp)) { Text("Videoskript bearbeiten") }

    val v = states?.get(fmt)
    when {
        v == null -> Text("Lade …", style = MaterialTheme.typography.bodySmall, color = muted)
        v.status == "queued" || v.status == "running" -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            val p = v.progress.toFloat().coerceIn(0f, 1f)
            if (v.status == "queued") LinearProgressIndicator(Modifier.fillMaxWidth()) else LinearProgressIndicator({ p }, Modifier.fillMaxWidth())
            Text(
                if (v.status == "queued") "Wartet auf den Medien-Worker …"
                else if (p < 0.25f && v.voice != null) "Stimme wird erzeugt … ${(p * 100).toInt()} %"
                else "Wird gerendert … ${(p * 100).toInt()} %",
                style = MaterialTheme.typography.bodySmall, color = muted,
            )
        }
        v.status == "done" -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            val f = file
            if (f != null) VideoPlayer(f, ratioOf(fmt))
            if (v.stale) Text("Skript, Karten, Profil oder Stimme wurden seitdem geändert – neu erstellen, damit das Video passt.",
                style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
            Text(
                listOfNotNull(
                    v.seconds?.let { "${it.toInt()} s" },
                    if (v.voice != null) "Stimme ${VOICE_NAME[v.voice] ?: v.voice}" else "ohne Stimme",
                    if (v.story) "KI-Storyboard" else "klassisch",
                    v.size?.let { "%.1f MB".format(it / 1_000_000.0) },
                ).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = muted,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (f == null) Button(enabled = !loading, onClick = { withFile { } }) { Text(if (loading) "Lade …" else "Abspielen") }
                OutlinedButton(enabled = !loading, onClick = { withFile { shareVideo(ctx, it, r.title) } }) { Text("Teilen") }
                OutlinedButton(onClick = { render() }) { Text("Neu erstellen") }
            }
        }
        else -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (v.status == "error") Text("Fehler beim Rendern: ${v.error ?: "unbekannt"}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            Text("Video mit animierten Karten, hochzählenden Zahlen und Untertiteln im Takt der Stimme. Wird auf dem Server erstellt (ca. 1–2 Minuten, keine LLM-Kosten).",
                style = MaterialTheme.typography.bodySmall, color = muted)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(withVoice, { withVoice = it })
                Text(if (withVoice) "  Mit Stimme ($voiceName)" else "  Ohne Stimme (eigene Aufnahme)", style = MaterialTheme.typography.bodyMedium)
            }
            Button(enabled = !story || sb?.beats?.isNotEmpty() == true, onClick = { render() }) { Text("Video erstellen") }
        }
    }
}

/** Wiedergabe mit Media3: Steuerleiste mit Suchleiste, Vollbild-Taste öffnet das Video bildschirmfüllend. */
@OptIn(UnstableApi::class)
@Composable
private fun VideoPlayer(file: File, ratio: Float) {
    val ctx = LocalContext.current
    val player = remember(file) {
        ExoPlayer.Builder(ctx).build().apply { setMediaItem(MediaItem.fromUri(android.net.Uri.fromFile(file))); prepare(); playWhenReady = true }
    }
    var fullscreen by remember { mutableStateOf(false) }
    DisposableEffect(player) { onDispose { player.release() } }
    fun view(c: android.content.Context, full: Boolean) = PlayerView(c).apply {
        this.player = player
        useController = true
        setShowNextButton(false)
        setShowPreviousButton(false)
        setFullscreenButtonState(full)
        setFullscreenButtonClickListener { fullscreen = !full }
    }
    if (!fullscreen) {
        val mod = if (ratio < 1f) Modifier.heightIn(max = 460.dp).aspectRatio(ratio) else Modifier.fillMaxWidth().aspectRatio(ratio)
        Box(mod.clip(RoundedCornerShape(10.dp)).background(Color.Black)) {
            AndroidView(factory = { view(it, false) }, modifier = Modifier.fillMaxSize(), onRelease = { it.player = null })
        }
    } else {
        Dialog(onDismissRequest = { fullscreen = false }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
            Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
                AndroidView(factory = { view(it, true) }, modifier = Modifier.fillMaxSize(), onRelease = { it.player = null })
            }
        }
    }
}

/**
 * Videoskript: alle Szenen in Reihenfolge mit Vorschau (wie im Video), darunter der gesprochene Text und die Texte auf
 * der Folie. Je Abschnitt wählbar, ob eine Faktenkarte oder großer Text erscheint. Speichern aktualisiert die Vorschau.
 */
@kotlin.OptIn(ExperimentalLayoutApi::class, androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun VideoScriptEditor(
    vm: AppViewModel, o: CreatorOut, r0: CreatorResult, fmt: String, story: Boolean, sb0: CreatorStoryboard?,
    onClose: () -> Unit, onSaved: (CreatorOut) -> Unit, onStoryboard: (CreatorStoryboard) -> Unit,
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    var r by remember { mutableStateOf(r0) }
    var scenes by remember { mutableStateOf<CreatorScenes?>(null) }
    var ver by remember { mutableIntStateOf(0) }
    var saving by remember { mutableStateOf(false) }
    var dirty by remember { mutableStateOf(false) }
    var textDirty by remember { mutableStateOf(false) }
    var beatsDirty by remember { mutableStateOf(false) }
    val beats = remember { mutableStateListOf(*(sb0?.beats ?: emptyList()).toTypedArray()) }
    var labels by remember { mutableStateOf(sb0?.labels ?: emptyMap()) }
    var adding by remember { mutableStateOf<String?>(null) }  // Abschnitt, in dem ein Baustein hinzugefügt wird

    var title by remember { mutableStateOf(r.title) }
    var hook by remember { mutableStateOf(r.hook) }
    var outro by remember { mutableStateOf(r.outro) }
    var points by remember { mutableStateOf(r.openPoints.joinToString("\n")) }
    var claim by remember { mutableStateOf(r.verdict?.claim ?: "") }
    var summary by remember { mutableStateOf(r.verdict?.summary ?: "") }
    val segText = remember { mutableStateListOf(*r.segments.map { it.text }.toTypedArray()) }
    val segCard = remember { mutableStateListOf<Int?>(*r.segments.map { it.card }.toTypedArray()) }
    val cText = remember { mutableStateListOf(*r.cards.map { it.text }.toTypedArray()) }
    val cBig = remember { mutableStateListOf(*r.cards.map { it.big }.toTypedArray()) }
    val cBy = remember { mutableStateListOf(*r.cards.map { it.by }.toTypedArray()) }
    val cBars = remember { mutableStateListOf(*r.cards.map { it.bars }.toTypedArray()) }

    suspend fun loadScenes() {
        vm.creatorScenes(o.id, fmt, story).onSuccess { sc ->
            scenes = sc
            sc.segmentCards.forEachIndexed { i, c -> if (i < segCard.size) segCard[i] = c }  // tatsächliche Zuordnung im Video
        }.onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
    }
    LaunchedEffect(Unit) { loadScenes() }

    fun body() = CreatorEditIn(
        title = title.trim(), hook = hook.trim(), outro = outro.trim(),
        segments = r.segments.mapIndexed { i, s -> CreatorSegmentIn(segText[i].trim(), s.refs, segCard[i], s.chapter) },
        cards = r.cards.mapIndexed { i, c -> CreatorCardIn(cText[i].trim(), c.status, cBy[i].trim(), c.refs, cBig[i].trim(), cBars[i]) },
        openPoints = points.lines().map { it.trim().trimStart('•', '-', ' ') }.filter { it.isNotEmpty() }.take(3),
        hashtags = r.hashtags, hookVariants = r.hookVariants, titleVariants = r.titleVariants,
        verdictClaim = if (r.verdict != null) claim.trim() else null,
        verdictSummary = if (r.verdict != null) summary.trim() else null,
        videoCardsManual = true, chapters = null,
    )
    fun save(close: Boolean) = scope.launch {
        if (segText.any { it.isBlank() } || cText.any { it.isBlank() }) {
            Toast.makeText(ctx, "Leere Abschnitte oder Karten bitte ausfüllen", Toast.LENGTH_LONG).show(); return@launch
        }
        saving = true
        var ok = true
        if (textDirty || !story) vm.creatorEdit(o.id, body()).onSuccess { out -> onSaved(out); out.result?.let { r = it }; textDirty = false }
            .onFailure { e -> ok = false; Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
        if (ok && story && beatsDirty) vm.creatorStoryboardSave(o.id, beats.toList()).onSuccess { nsb ->
            val lost = nsb.dropped.size - (sb0?.dropped?.size ?: 0)
            if (lost > 0) Toast.makeText(ctx, "$lost Baustein(e) verworfen: " + nsb.dropped.takeLast(lost).joinToString("; ") { it.reason }, Toast.LENGTH_LONG).show()
            beats.clear(); beats.addAll(nsb.beats); labels = nsb.labels; onStoryboard(nsb); beatsDirty = false
            vm.creatorGet(o.id).onSuccess(onSaved)
        }.onFailure { e -> ok = false; Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
        if (ok) {
            dirty = false; ver++
            if (close) onClose() else loadScenes()
        }
        saving = false
    }

    fun partText(key: String): String = when (key) {
        "hook" -> hook
        "outro" -> outro
        else -> key.removePrefix("seg").toIntOrNull()?.let { segText.getOrNull(it) } ?: ""
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Scaffold(topBar = {
            androidx.compose.material3.TopAppBar(
                title = { Text(if (story) "Videoskript · Storyboard" else "Videoskript") },
                navigationIcon = { TextButton(onClick = onClose) { Text("Schließen") } },
                actions = { TextButton(enabled = !saving, onClick = { save(true) }) { Text(if (saving) "Speichere …" else "Speichern") } },
            )
        }) { pad ->
            Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Gesprochener Text wird vorgelesen und als Untertitel gezeigt; Folientexte stehen im Bild. Nach Änderungen gilt die Belegprüfung als veraltet – danach „Meine Fassung prüfen“ und das Video neu erstellen.",
                    style = MaterialTheme.typography.bodySmall, color = muted)
                val sc = scenes
                if (sc == null) { CircularProgressIndicator(); return@Column }
                val ratio = ratioOf(fmt)
                sc.scenes.forEach { s ->
                    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.35f)).padding(10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("${s.n + 1}. ${s.label} · ${mmss(s.start)}–${mmss(s.end)}", style = MaterialTheme.typography.titleSmall)
                        AsyncImage(
                            model = ServerAuth.url("/creator/${o.id}/video/scene/${s.n}.png?fmt=$fmt&w=${if (ratio < 1f) 540 else 960}&story=$story&v=$ver"), contentDescription = "Vorschau Szene ${s.n + 1}",
                            contentScale = ContentScale.Fit,
                            modifier = (if (ratio < 1f) Modifier.width(170.dp) else Modifier.fillMaxWidth()).aspectRatio(ratio).clip(RoundedCornerShape(8.dp)).background(Color.Black),
                        )
                        when (s.kind) {
                            "cover" -> OutlinedTextField(title, { title = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Titel (Folie)") })
                            "verdict" -> if (r.verdict != null) {
                                OutlinedTextField(claim, { claim = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Behauptung (Folie)") })
                                Text("Einordnung: ${r.verdict?.rating}", style = MaterialTheme.typography.bodySmall, color = muted)
                                OutlinedTextField(summary, { summary = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Begründung (Folie)") })
                            }
                            "fact" -> s.card?.let { ci -> if (ci < cText.size) CardFields(ci, r.cards[ci].status, cText, cBig, cBy, cBars) { dirty = true; textDirty = true } }
                            "end" -> OutlinedTextField(points, { points = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Was noch offen ist (Folie, je Zeile ein Punkt)") }, minLines = 2)
                            "beat" -> s.beat?.takeIf { it < beats.size }?.let { bi ->
                                BeatFields(beats[bi], labels, r, onChange = { nb -> beats[bi] = nb; dirty = true; beatsDirty = true },
                                    onDelete = { beats.removeAt(bi); dirty = true; beatsDirty = true })
                            }
                        }
                        s.parts.forEach { key ->
                            when {
                                key == "hook" -> OutlinedTextField(hook, { hook = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Einstieg (gesprochen)") })
                                key == "outro" -> OutlinedTextField(outro, { outro = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(), label = { Text("Schluss (gesprochen)") })
                                key.startsWith("seg") -> key.removePrefix("seg").toIntOrNull()?.takeIf { it < segText.size }?.let { i ->
                                    OutlinedTextField(segText[i], { segText[i] = it; dirty = true; textDirty = true }, Modifier.fillMaxWidth(),
                                        label = { Text("Abschnitt ${i + 1} (gesprochen" + (if (s.kind == "caption") ", groß im Bild)" else ")")) })
                                    Text(if (story) "Zu Beginn im Bild:" else "Im Bild:", style = MaterialTheme.typography.labelMedium, color = muted)
                                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        FilterChip(segCard[i] == null, { segCard[i] = null; dirty = true; textDirty = true }, label = { Text("Großer Text") })
                                        r.cards.forEachIndexed { ci, c ->
                                            FilterChip(segCard[i] == ci + 1, { segCard[i] = ci + 1; dirty = true; textDirty = true },
                                                label = { Text("Karte ${ci + 1}: " + (c.big.ifBlank { c.text }).take(18) + "…") })
                                        }
                                    }
                                }
                            }
                            if (story && s.parts.lastOrNull() == key) {
                                if (adding == key) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    ADDABLE.forEach { blk ->
                                        androidx.compose.material3.AssistChip(onClick = {
                                            val words = partText(key).split(Regex("\\s+")).filter { it.isNotBlank() }
                                            val at = words.drop(words.size / 2).take(2).joinToString(" ")
                                            beats.add(CreatorBeat(part = key, at = at, block = blk, refs = partRefs(r, key)))
                                            adding = null; dirty = true; beatsDirty = true
                                        }, label = { Text(labels[blk] ?: blk) })
                                    }
                                } else TextButton(onClick = { adding = key }) { Text("+ Baustein in diesem Abschnitt") }
                            }
                        }
                    }
                }
                if (story) {
                    // neue Bausteine erscheinen erst nach dem Speichern als eigene Szene
                    val pending = beats.withIndex().filter { (i, _) -> sc.scenes.none { it.beat == i } }
                    if (pending.isNotEmpty()) {
                        SectionLabel("Neue bzw. nicht gezeigte Bausteine")
                        Text("Erscheinen nach dem Speichern als Szene – oder fallen bei der Prüfung mit Grund weg (zu dicht am vorigen, Wert nicht im Material …).",
                            style = MaterialTheme.typography.bodySmall, color = muted)
                        pending.forEach { (bi, b) ->
                            BeatFields(b, labels, r, onChange = { nb -> beats[bi] = nb; dirty = true; beatsDirty = true },
                                onDelete = { beats.removeAt(bi); dirty = true; beatsDirty = true })
                        }
                    }
                }
                // Karten, die keinem Abschnitt zugeordnet sind (erscheinen nicht im Video, aber im Carousel)
                val shown = sc.scenes.mapNotNull { it.card }.toSet()
                r.cards.indices.filter { it !in shown }.takeIf { it.isNotEmpty() }?.let { rest ->
                    SectionLabel("Karten ohne Szene")
                    Text("Diese Karten stehen im Carousel, im Video aber nur, wenn ein Abschnitt sie zeigt.", style = MaterialTheme.typography.bodySmall, color = muted)
                    rest.forEach { ci -> CardFields(ci, r.cards[ci].status, cText, cBig, cBy, cBars) { dirty = true; textDirty = true } }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(enabled = !saving, onClick = { save(false) }) { Text(if (saving) "Speichere …" else "Speichern & Vorschau") }
                    OutlinedButton(enabled = !saving, onClick = { save(true) }) { Text("Speichern & schließen") }
                }
                if (dirty) Text("Ungespeicherte Änderungen – die Vorschau zeigt den letzten gespeicherten Stand.", style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
            }
        }
    }
}

private val ADDABLE = listOf("photo", "portrait", "kinetic", "number", "compare", "bars", "line", "donut", "icons", "parliament", "steps", "timeline", "people",
    "quote", "highlight", "headlines", "map", "versus", "bubbles", "coverage", "card")

private fun partRefs(r: CreatorResult, key: String): List<String> =
    key.removePrefix("seg").toIntOrNull()?.let { r.segments.getOrNull(it)?.refs } ?: emptyList()

/** Felder eines Storyboard-Bausteins je nach Art: Anker, Überschrift, Werte, Einträge, Quellen, Übergang. */
@kotlin.OptIn(ExperimentalLayoutApi::class)
@Composable
private fun BeatFields(b: CreatorBeat, labels: Map<String, String>, r: CreatorResult, onChange: (CreatorBeat) -> Unit, onDelete: () -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val blk = b.block
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Baustein: ${labels[blk] ?: blk}", style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
            TextButton(onClick = onDelete) { Text("Entfernen") }
        }
        b.check?.takeIf { it.verdict.isNotEmpty() && it.verdict != "belegt" }?.let { ck ->
            Text("⚠ Belegprüfung: ${ck.verdict}" + (ck.note?.let { ": $it" } ?: "") + if (ck.verdict in setOf("nicht_belegt", "widerspricht")) " – wird im Video ausgelassen" else "",
                style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
        }
        OutlinedTextField(b.at, { onChange(b.copy(at = it)) }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Erscheint bei (Wörter aus dem gesprochenen Text)") })
        if (blk in setOf("bars", "line", "parliament", "steps", "timeline", "map", "versus", "bubbles", "number", "donut", "icons", "quote", "compare", "people"))
            OutlinedTextField(b.title, { onChange(b.copy(title = it.take(60))) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Überschrift (optional)") })
        when (blk) {
            "kinetic" -> OutlinedTextField(b.text, { onChange(b.copy(text = it)) }, Modifier.fillMaxWidth(), label = { Text("Kernsatz (wörtlich aus dem Abschnitt)") })
            "photo" -> {
                OutlinedTextField(b.label, { onChange(b.copy(label = it.take(70), image = null)) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text("Bildunterschrift (was sicher zu sehen ist)") })
                OutlinedTextField(b.query, { onChange(b.copy(query = it.take(80), image = null)) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text("Suchbegriffe (am besten Englisch)") })
                b.image?.let { img ->
                    val t = (img["title"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: ""
                    val who = (img["author"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: ""
                    val lic = (img["license"] as? kotlinx.serialization.json.JsonPrimitive)?.content ?: ""
                    Text("Foto: $t – $who, $lic", style = MaterialTheme.typography.bodySmall, color = muted)
                } ?: Text("Foto wird beim Speichern gesucht (Wikimedia Commons) und geprüft.", style = MaterialTheme.typography.bodySmall, color = muted)
            }
            "portrait" -> {
                OutlinedTextField(b.label, { onChange(b.copy(label = it, image = null)) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text("Name (wie im Material)") })
                OutlinedTextField(b.text, { onChange(b.copy(text = it.take(60))) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text("Funktion / Partei") })
                Text(if (b.image != null) "Foto aus Wikidata/Wikimedia Commons (Nachweis im Video)" else "Ohne Foto: Monogramm",
                    style = MaterialTheme.typography.bodySmall, color = muted)
            }
            "quote" -> {
                OutlinedTextField(b.text, { onChange(b.copy(text = it)) }, Modifier.fillMaxWidth(), label = { Text("Zitat (wörtlich aus dem Material)") })
                OutlinedTextField(b.by, { onChange(b.copy(by = it)) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Wer sagt das? (Name, Funktion)") })
                OutlinedTextField(b.mark, { onChange(b.copy(mark = it)) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Anstreichen (Wörter aus dem Zitat, optional)") })
            }
            "highlight" -> {
                OutlinedTextField(b.text, { onChange(b.copy(text = it)) }, Modifier.fillMaxWidth(), label = { Text("Textstelle (wörtlich aus dem Material der Quelle)") })
                OutlinedTextField(b.mark, { onChange(b.copy(mark = it)) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Anstreichen (Wörter aus der Textstelle)") })
            }
            "compare" -> OutlinedTextField(b.label, { onChange(b.copy(label = it)) }, Modifier.fillMaxWidth(), label = { Text("Unterzeile (optional)") })
            "number", "donut" -> {
                OutlinedTextField(b.value, { onChange(b.copy(value = it)) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text(if (blk == "donut") "Anteil in Prozent (wie im Material)" else "Zahl (wie im Material)") })
                OutlinedTextField(b.label, { onChange(b.copy(label = it)) }, Modifier.fillMaxWidth(), label = { Text("Bedeutung") })
            }
            "icons" -> {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(b.value, { onChange(b.copy(value = it)) }, Modifier.weight(1f), singleLine = true, label = { Text("X") })
                    NumberField(b.total, "von Y", Modifier.weight(1f)) { onChange(b.copy(total = it)) }
                }
                OutlinedTextField(b.label, { onChange(b.copy(label = it)) }, Modifier.fillMaxWidth(), label = { Text("Was wird gezählt?") })
            }
            "map" -> {
                OutlinedTextField(b.region, { onChange(b.copy(region = it)) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Land oder Bundesland") })
                OutlinedTextField(b.label, { onChange(b.copy(label = it)) }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Bezug (optional)") })
            }
            "card" -> FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                r.cards.forEachIndexed { ci, c -> FilterChip(b.card == ci + 1, { onChange(b.copy(card = ci + 1)) }, label = { Text("Karte ${ci + 1}: " + c.text.take(16) + "…") }) }
            }
            "headlines", "coverage" -> {}
            else -> {}
        }
        if (blk == "parliament") Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            NumberField(b.total, "Sitze gesamt", Modifier.weight(1f)) { onChange(b.copy(total = it)) }
            NumberField(b.needed, "Mehrheit ab", Modifier.weight(1f)) { onChange(b.copy(needed = it)) }
        }
        if (blk == "steps") NumberField(b.active?.toDouble(), "Aktueller Schritt (Nummer, optional)", Modifier.fillMaxWidth()) { onChange(b.copy(active = it?.toInt())) }
        val itemKind = when (blk) {
            "bars", "line", "parliament", "compare" -> "num"
            "steps" -> "label"
            "timeline", "versus", "bubbles", "people", "map" -> "text"
            else -> null
        }
        if (itemKind != null) {
            b.items.forEachIndexed { ii, it ->
                fun set(n: CreatorItem) = onChange(b.copy(items = b.items.toMutableList().also { l -> l[ii] = n }))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(it.label, { v -> set(it.copy(label = v, image = if (v == it.label) it.image else null)) }, Modifier.weight(1.2f), singleLine = itemKind != "label" && blk != "people",
                        label = { Text(when (blk) { "timeline" -> "Datum"; "bubbles" -> "Bubble"; "steps" -> "Schritt ${ii + 1}"; "people" -> "Name"; "map" -> "Weitere Region"; else -> "Bezeichnung" }) })
                    when (itemKind) {
                        "num" -> {
                            NumberField(it.value, "Wert", Modifier.weight(0.8f)) { d -> set(it.copy(value = d)) }
                            if (blk != "parliament") OutlinedTextField(it.shown, { v -> set(it.copy(shown = v)) }, Modifier.weight(0.9f), singleLine = true, label = { Text("Anzeige") })
                        }
                        "text" -> OutlinedTextField(it.text, { v -> set(it.copy(text = v)) }, Modifier.weight(1.6f),
                            label = { Text(when (blk) { "people" -> "Rolle"; "map" -> "Bezug"; else -> "Text" }) })
                    }
                    TextButton(onClick = { onChange(b.copy(items = b.items.filterIndexed { j, _ -> j != ii })) }) { Text("✕") }
                }
            }
            TextButton(onClick = { onChange(b.copy(items = b.items + CreatorItem())) }) { Text("+ Eintrag") }
        }
        if (blk !in setOf("kinetic", "card", "coverage", "verdict", "photo")) {
            OutlinedTextField(b.refs.joinToString(", "), { v -> onChange(b.copy(refs = v.split(",").map { it.trim() }.filter { it.isNotEmpty() })) },
                Modifier.fillMaxWidth(), singleLine = true, label = { Text("Quellen (S-IDs, z. B. S1, S3)") },
                supportingText = { Text(b.refs.mapNotNull { r.sources[it]?.name }.distinct().joinToString(", ").ifEmpty { "Ohne Quelle wird der Baustein verworfen" }) })
        }
        Text("Übergang", style = MaterialTheme.typography.labelMedium, color = muted)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("auto" to "Automatisch", "push" to "Schieben", "zoom" to "Zoom", "wipe" to "Wischen", "iris" to "Iris", "slide" to "Schub",
                "split" to "Teilen", "fade" to "Blende").forEach { (k, l) ->
                FilterChip(b.transition == k, { onChange(b.copy(transition = k)) }, label = { Text(l) })
            }
        }
    }
}

@Composable
private fun NumberField(value: Double?, label: String, modifier: Modifier, onValue: (Double?) -> Unit) {
    var raw by remember { mutableStateOf(value?.let { numText(it) } ?: "") }
    OutlinedTextField(raw, { v ->
        raw = v
        if (v.isBlank()) onValue(null) else v.replace(',', '.').toDoubleOrNull()?.let(onValue)
    }, modifier, singleLine = true, label = { Text(label) },
        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Decimal))
}

private fun mmss(s: Double): String = "%d:%02d".format(s.toInt() / 60, s.toInt() % 60)

/** Folientexte einer Faktenkarte: Kernzahl, Aussage, Urheber und Balken (Bezeichnung, Wert, Anzeige). */
@Composable
private fun CardFields(
    ci: Int, status: String, cText: MutableList<String>, cBig: MutableList<String>, cBy: MutableList<String>,
    cBars: MutableList<List<CreatorBar>>, onChange: () -> Unit,
) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("Karte ${ci + 1} · $status", style = MaterialTheme.typography.labelMedium, color = muted)
        OutlinedTextField(cBig[ci], { cBig[ci] = it.take(40); onChange() }, Modifier.fillMaxWidth(), singleLine = true,
            label = { Text("Kernzahl (Folie, zählt hoch; leer = keine)") })
        OutlinedTextField(cText[ci], { cText[ci] = it.take(400); onChange() }, Modifier.fillMaxWidth(), label = { Text("Aussage (Folie)") })
        if (status in setOf("umstritten", "meinung"))
            OutlinedTextField(cBy[ci], { cBy[ci] = it; onChange() }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Wer sagt das? (Folie)") })
        cBars[ci].forEachIndexed { bi, b ->
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(b.label, { v -> cBars[ci] = cBars[ci].toMutableList().also { it[bi] = b.copy(label = v.take(30)) }; onChange() },
                    Modifier.weight(1.2f), singleLine = true, label = { Text("Balken ${bi + 1}") })
                OutlinedTextField(b.shown, { v -> cBars[ci] = cBars[ci].toMutableList().also { it[bi] = b.copy(shown = v.take(20)) }; onChange() },
                    Modifier.weight(1f), singleLine = true, label = { Text("Anzeige") })
                var raw by remember(ci, bi) { mutableStateOf(numText(b.value)) }
                OutlinedTextField(raw, { v ->
                    raw = v
                    v.replace(',', '.').toDoubleOrNull()?.let { d -> cBars[ci] = cBars[ci].toMutableList().also { it[bi] = b.copy(value = d) }; onChange() }
                }, Modifier.weight(0.8f), singleLine = true, label = { Text("Wert") },
                    keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Decimal))
            }
        }
    }
}

private fun numText(d: Double): String = if (d % 1.0 == 0.0) d.toLong().toString() else d.toString().replace('.', ',')

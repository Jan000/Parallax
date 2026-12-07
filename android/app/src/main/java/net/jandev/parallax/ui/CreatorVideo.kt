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
import net.jandev.parallax.data.CreatorScenes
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
        vm.creatorVideoRender(o.id, withVoice, fmt).onSuccess { v -> states = (states ?: emptyMap()) + (fmt to v) }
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

    if (scriptOpen) VideoScriptEditor(vm, o, r, fmt, onClose = { scriptOpen = false }, onSaved = onChanged)

    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        VIDEO_FORMATS.forEach { (k, l) ->
            val st = states?.get(k)?.status
            FilterChip(fmt == k, { fmt = k }, label = { Text(l + when (st) { "done" -> " ✓"; "queued", "running" -> " …"; else -> "" }) })
        }
    }
    Text(VIDEO_HINT[fmt] ?: "", style = MaterialTheme.typography.bodySmall, color = muted)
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
            Button(onClick = { render() }) { Text("Video erstellen") }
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
fun VideoScriptEditor(vm: AppViewModel, o: CreatorOut, r0: CreatorResult, fmt: String, onClose: () -> Unit, onSaved: (CreatorOut) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    var r by remember { mutableStateOf(r0) }
    var scenes by remember { mutableStateOf<CreatorScenes?>(null) }
    var ver by remember { mutableIntStateOf(0) }
    var saving by remember { mutableStateOf(false) }
    var dirty by remember { mutableStateOf(false) }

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
        vm.creatorScenes(o.id, fmt).onSuccess { sc ->
            scenes = sc
            sc.segmentCards.forEachIndexed { i, c -> if (i < segCard.size) segCard[i] = c }  // tatsächliche Zuordnung im Video
        }.onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
    }
    LaunchedEffect(Unit) { loadScenes() }

    fun body() = CreatorEditIn(
        title = title.trim(), hook = hook.trim(), outro = outro.trim(),
        segments = r.segments.mapIndexed { i, s -> CreatorSegmentIn(segText[i].trim(), s.refs, segCard[i]) },
        cards = r.cards.mapIndexed { i, c -> CreatorCardIn(cText[i].trim(), c.status, cBy[i].trim(), c.refs, cBig[i].trim(), cBars[i]) },
        openPoints = points.lines().map { it.trim().trimStart('•', '-', ' ') }.filter { it.isNotEmpty() }.take(3),
        hashtags = r.hashtags, hookVariants = r.hookVariants, titleVariants = r.titleVariants,
        verdictClaim = if (r.verdict != null) claim.trim() else null,
        verdictSummary = if (r.verdict != null) summary.trim() else null,
        videoCardsManual = true,
    )
    fun save(close: Boolean) = scope.launch {
        if (segText.any { it.isBlank() } || cText.any { it.isBlank() }) {
            Toast.makeText(ctx, "Leere Abschnitte oder Karten bitte ausfüllen", Toast.LENGTH_LONG).show(); return@launch
        }
        saving = true
        vm.creatorEdit(o.id, body()).onSuccess { out ->
            onSaved(out); out.result?.let { r = it }; dirty = false; ver++
            if (close) onClose() else loadScenes()
        }.onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
        saving = false
    }

    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Scaffold(topBar = {
            androidx.compose.material3.TopAppBar(
                title = { Text("Videoskript") },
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
                            model = ServerAuth.url("/creator/${o.id}/video/scene/${s.n}.png?fmt=$fmt&w=${if (ratio < 1f) 540 else 960}&v=$ver"), contentDescription = "Vorschau Szene ${s.n + 1}",
                            contentScale = ContentScale.Fit,
                            modifier = (if (ratio < 1f) Modifier.width(170.dp) else Modifier.fillMaxWidth()).aspectRatio(ratio).clip(RoundedCornerShape(8.dp)).background(Color.Black),
                        )
                        when (s.kind) {
                            "cover" -> OutlinedTextField(title, { title = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Titel (Folie)") })
                            "verdict" -> if (r.verdict != null) {
                                OutlinedTextField(claim, { claim = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Behauptung (Folie)") })
                                Text("Einordnung: ${r.verdict?.rating}", style = MaterialTheme.typography.bodySmall, color = muted)
                                OutlinedTextField(summary, { summary = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Begründung (Folie)") })
                            }
                            "fact" -> s.card?.let { ci -> if (ci < cText.size) CardFields(ci, r.cards[ci].status, cText, cBig, cBy, cBars) { dirty = true } }
                            "end" -> OutlinedTextField(points, { points = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Was noch offen ist (Folie, je Zeile ein Punkt)") }, minLines = 2)
                        }
                        s.parts.forEach { key ->
                            when {
                                key == "hook" -> OutlinedTextField(hook, { hook = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Einstieg (gesprochen)") })
                                key == "outro" -> OutlinedTextField(outro, { outro = it; dirty = true }, Modifier.fillMaxWidth(), label = { Text("Schluss (gesprochen)") })
                                key.startsWith("seg") -> key.removePrefix("seg").toIntOrNull()?.takeIf { it < segText.size }?.let { i ->
                                    OutlinedTextField(segText[i], { segText[i] = it; dirty = true }, Modifier.fillMaxWidth(),
                                        label = { Text("Abschnitt ${i + 1} (gesprochen" + (if (s.kind == "caption") ", groß im Bild)" else ")")) })
                                    Text("Im Bild:", style = MaterialTheme.typography.labelMedium, color = muted)
                                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        FilterChip(segCard[i] == null, { segCard[i] = null; dirty = true }, label = { Text("Großer Text") })
                                        r.cards.forEachIndexed { ci, c ->
                                            FilterChip(segCard[i] == ci + 1, { segCard[i] = ci + 1; dirty = true },
                                                label = { Text("Karte ${ci + 1}: " + (c.big.ifBlank { c.text }).take(18) + "…") })
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                // Karten, die keinem Abschnitt zugeordnet sind (erscheinen nicht im Video, aber im Carousel)
                val shown = sc.scenes.mapNotNull { it.card }.toSet()
                r.cards.indices.filter { it !in shown }.takeIf { it.isNotEmpty() }?.let { rest ->
                    SectionLabel("Karten ohne Szene")
                    Text("Diese Karten stehen im Carousel, im Video aber nur, wenn ein Abschnitt sie zeigt.", style = MaterialTheme.typography.bodySmall, color = muted)
                    rest.forEach { ci -> CardFields(ci, r.cards[ci].status, cText, cBig, cBy, cBars) { dirty = true } }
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

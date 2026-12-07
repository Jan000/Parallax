package net.jandev.parallax.ui

import android.widget.Toast
import android.widget.VideoView
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import net.jandev.parallax.data.CreatorOut
import net.jandev.parallax.data.CreatorVideo
import java.io.File

private val VOICE_NAME = mapOf("thorsten" to "Thorsten", "kerstin" to "Kerstin")

/**
 * Animiertes Video (9:16) aus Skript und Faktenkarten: wird lokal auf dem Server gerendert (Skia + Piper-Stimme),
 * Fortschritt per Abfrage, danach Vorschau im Bildschirm und Teilen als MP4.
 */
@Composable
fun CreatorVideoSection(vm: AppViewModel, o: CreatorOut, title: String, voiceName: String, editedAt: String?) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    var video by remember(o.id) { mutableStateOf<CreatorVideo?>(null) }
    var withVoice by rememberSaveable { mutableStateOf(true) }
    var file by remember(o.id) { mutableStateOf<File?>(null) }
    var loading by remember { mutableStateOf(false) }
    val busy = video?.status == "queued" || video?.status == "running"

    // Status laden; während des Renderns alle 2 s nachfragen
    LaunchedEffect(o.id, editedAt) { vm.creatorVideo(o.id).onSuccess { video = it } }
    LaunchedEffect(o.id, busy) {
        while (busy) {
            delay(2000)
            vm.creatorVideo(o.id).onSuccess { video = it }
            if (video?.status != "queued" && video?.status != "running") break
        }
    }
    fun render() = scope.launch {
        file = null
        vm.creatorVideoRender(o.id, withVoice).onSuccess { video = it }
            .onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
    }
    fun withFile(action: (File) -> Unit) = scope.launch {
        val v = video ?: return@launch
        file?.let { return@launch action(it) }
        loading = true
        vm.creatorVideoFile(ctx, o.id, v.hash ?: v.finished?.filter(Char::isDigit) ?: "x")
            .onSuccess { file = it; action(it) }
            .onFailure { e -> Toast.makeText(ctx, e.message, Toast.LENGTH_LONG).show() }
        loading = false
    }

    val v = video
    when {
        v == null -> Text("Lade …", style = MaterialTheme.typography.bodySmall, color = muted)
        busy -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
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
            if (f != null) VideoPreview(f)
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
                if (f == null) Button(enabled = !loading, onClick = { withFile { } }) { Text(if (loading) "Lade …" else "Ansehen") }
                OutlinedButton(enabled = !loading, onClick = { withFile { shareVideo(ctx, it, title) } }) { Text("Teilen") }
                OutlinedButton(onClick = { render() }) { Text("Neu erstellen") }
            }
        }
        else -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (v.status == "error") Text("Fehler beim Rendern: ${v.error ?: "unbekannt"}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            Text("9:16-Video mit animierten Karten, hochzählenden Zahlen und Untertiteln im Takt der Stimme. Wird auf dem Server erstellt (ca. 1–2 Minuten, keine LLM-Kosten).",
                style = MaterialTheme.typography.bodySmall, color = muted)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(withVoice, { withVoice = it })
                Text(if (withVoice) "  Mit Stimme ($voiceName)" else "  Ohne Stimme (eigene Aufnahme)", style = MaterialTheme.typography.bodyMedium)
            }
            Button(onClick = { render() }) { Text("Video erstellen") }
        }
    }
}

/** Vorschau im Bildschirm: Tippen startet bzw. pausiert. */
@Composable
private fun VideoPreview(file: File) {
    var view by remember { mutableStateOf<VideoView?>(null) }
    DisposableEffect(file) { onDispose { view?.stopPlayback() } }
    Box(Modifier.padding(vertical = 4.dp).width(220.dp).aspectRatio(9f / 16f).clip(RoundedCornerShape(10.dp))) {
        AndroidView(
            factory = { c ->
                VideoView(c).apply {
                    setVideoPath(file.path)
                    setOnPreparedListener { it.isLooping = false; start() }
                    setOnClickListener { if (isPlaying) pause() else start() }
                    view = this
                }
            },
            modifier = Modifier.fillMaxWidth().aspectRatio(9f / 16f),
        )
    }
}

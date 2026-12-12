package net.jandev.parallax.ui

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.CookieManager
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import coil3.ImageLoader
import coil3.compose.AsyncImage
import coil3.network.okhttp.OkHttpNetworkFetcherFactory
import coil3.request.crossfade
import kotlinx.coroutines.launch
import net.jandev.parallax.data.AddSourceRequest
import net.jandev.parallax.data.ArticleText
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.MediaSettingsUpdate
import net.jandev.parallax.data.ServerAuth
import net.jandev.parallax.data.Source
import net.jandev.parallax.data.SourceDiscovery
import net.jandev.parallax.data.SourcePatch
import okhttp3.OkHttpClient

// ---------------------------------------------------------------- Bilder

/** Coil-Loader: hängt das API-Token nur an Anfragen an den eigenen Server. */
fun parallaxImageLoader(ctx: Context): ImageLoader {
    val client = OkHttpClient.Builder().addInterceptor { chain ->
        val req = chain.request()
        val base = ServerAuth.base.trimEnd('/')
        if (base.isNotEmpty() && req.url.toString().startsWith(base)) {
            chain.proceed(req.newBuilder().header("Authorization", "Bearer ${ServerAuth.token}").build())
        } else chain.proceed(req)
    }.build()
    return ImageLoader.Builder(ctx)
        .components { add(OkHttpNetworkFetcherFactory(callFactory = { client })) }
        .crossfade(true)
        .build()
}

/** Global geschaltete Bildanzeige (Einstellung „Bilder anzeigen“). */
object ImagePrefs {
    var show by mutableStateOf(true)
}

@Composable
fun Thumb(path: String?, width: Dp, height: Dp, modifier: Modifier = Modifier, overlay: String? = null) {
    if (path == null || !ImagePrefs.show) return
    Box(modifier.size(width, height).clip(RoundedCornerShape(6.dp)).background(MaterialTheme.colorScheme.surfaceVariant)) {
        AsyncImage(model = ServerAuth.url(path), contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        if (overlay != null) {
            Text(
                overlay,
                color = Color.White,
                style = MaterialTheme.typography.labelSmall,
                modifier = Modifier.align(Alignment.BottomEnd).padding(3.dp)
                    .background(Color.Black.copy(alpha = 0.65f), RoundedCornerShape(3.dp)).padding(horizontal = 4.dp, vertical = 1.dp),
            )
        }
    }
}

fun durationText(s: Int?): String? {
    if (s == null || s <= 0) return null
    val h = s / 3600; val m = (s % 3600) / 60; val sec = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, sec) else "%d:%02d".format(m, sec)
}

/** „▶ 12:34“ bzw. „🎧 45:00“ für Video/Audio. */
fun mediaOverlay(type: String, duration: Int?): String? = when (type) {
    "video" -> "▶ " + (durationText(duration) ?: "Video")
    "audio" -> "🎧 " + (durationText(duration) ?: "Audio")
    else -> null
}

fun transcriptLabel(t: String?): String? = when (t) {
    "subtitles" -> "Transkript (Untertitel)"
    "whisper" -> "Transkript (Whisper)"
    "pending" -> "Transkript folgt"
    else -> null
}

/** Video/Audio in der passenden App öffnen (YouTube-App, Player), sonst Browser. */
fun openMedia(ctx: Context, url: String) {
    runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }.onFailure { openUrl(ctx, url) }
}

@Composable
fun TranscriptDialog(vm: AppViewModel, articleId: Long, onDismiss: () -> Unit) {
    var data by remember { mutableStateOf<Result<ArticleText>?>(null) }
    LaunchedEffect(articleId) { data = vm.articleText(articleId) }
    val ctx = LocalContext.current
    AlertDialog(
        onDismissRequest = onDismiss,
        confirmButton = { TextButton(onClick = onDismiss) { Text("Schließen") } },
        dismissButton = {
            data?.getOrNull()?.let { a ->
                androidx.compose.foundation.layout.Row {
                    TextButton(onClick = { vm.listen("article", articleId); onDismiss() }) { Text("Vorlesen") }
                    TextButton(onClick = { shareText(ctx, a.title, "${a.title}\n${a.sourceName}\n\n${a.text ?: a.lead ?: ""}\n\n${a.url}") }) { Text("Teilen") }
                }
            }
        },
        title = { Text(data?.getOrNull()?.title ?: "Text", maxLines = 3, overflow = TextOverflow.Ellipsis) },
        text = {
            val r = data
            when {
                r == null -> CircularProgressIndicator()
                r.isFailure -> Text(r.exceptionOrNull()?.message ?: "Fehler", color = MaterialTheme.colorScheme.error)
                else -> {
                    val a = r.getOrThrow()
                    Column(Modifier.heightIn(max = 480.dp).verticalScroll(rememberScrollState())) {
                        Text(
                            listOfNotNull(a.sourceName, transcriptLabel(a.transcript), durationText(a.durationS)).joinToString(" · "),
                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Spacer(Modifier.height(8.dp))
                        Text(a.text ?: a.lead ?: "Kein Text vorhanden – nur Titel/Beschreibung.", style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        },
    )
}

// ---------------------------------------------------------------- Quellen

private fun kindLabel(k: String) = when (k) {
    "youtube" -> "YouTube"
    "mediathek" -> "Mediathek"
    "podcast" -> "Podcast"
    else -> "Web"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SourcesScreen(vm: AppViewModel, onBack: () -> Unit, onYoutube: () -> Unit, onLogin: (Int) -> Unit = {}) {
    val sources by vm.sources.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    val media by vm.media.collectAsStateWithLifecycle()
    var tab by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(Unit) { vm.loadSources(); vm.loadMedia() }
    Scaffold(topBar = { SimpleTopBar("Quellen", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            val list = (sources as? Load.Ok)?.value.orEmpty()
            val nSuggested = list.count { it.suggested }
            PrimaryTabRow(selectedTabIndex = tab) {
                Tab(tab == 0, { tab = 0 }, text = { Text("Aktiv") })
                Tab(tab == 1, { tab = 1 }, text = { Text(if (nSuggested > 0) "Neu ($nSuggested)" else "Neu", maxLines = 1) })
                Tab(tab == 2, { tab = 2 }, text = { Text("Hinzufügen") })
            }
            // Hinweis, wenn YouTube-Transkripte auf eine (neue) Anmeldung warten
            val yt = (media as? Load.Ok)?.value?.status?.youtube
            val hasYt = list.any { it.kind == "youtube" && it.active }
            if (tab == 0 && hasYt && yt != null && (!yt.cookiesPresent || yt.state == "expired")) {
                Card(
                    Modifier.fillMaxWidth().padding(12.dp).clickable(onClick = onYoutube),
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
                ) {
                    Column(Modifier.padding(12.dp)) {
                        Text(if (yt.cookiesPresent) "YouTube-Anmeldung abgelaufen" else "YouTube: noch nicht angemeldet", style = MaterialTheme.typography.titleSmall)
                        Text("Videos erscheinen mit Titel + Beschreibung, Transkripte erst nach Anmeldung. Tippen zum Anmelden.", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            when (val s = sources) {
                Load.Loading -> Box(Modifier.fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> when (tab) {
                    0 -> SourceList(vm, bubbles, s.value.filter { !it.suggested }, suggested = false, onLogin = onLogin)
                    1 -> SourceList(vm, bubbles, s.value.filter { it.suggested }, suggested = true, onLogin = onLogin)
                    else -> AddSourcePane(vm, bubbles) { tab = 0 }
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun SourceList(vm: AppViewModel, bubbles: List<Bubble>, list: List<Source>, suggested: Boolean, onLogin: (Int) -> Unit = {}) {
    var edit by remember { mutableStateOf<Source?>(null) }
    if (list.isEmpty()) {
        Text(if (suggested) "Keine offenen Vorschläge." else "Keine Quellen.", Modifier.padding(24.dp))
        return
    }
    LazyColumn(Modifier.padding(horizontal = 16.dp)) {
        if (suggested) item {
            Text(
                "${list.size} geprüfte Quellen aus dem Katalog. Aktivieren nimmt sie in die Auswertung auf. Videos/Podcasts werden transkribiert (Untertitel bzw. lokales Whisper).",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 8.dp),
            )
        }
        bubbles.forEach { b ->
            val inB = list.filter { it.bubbleId == b.id }
            if (inB.isEmpty()) return@forEach
            item(key = "b${b.id}") { SectionLabel(b.name) }
            items(inB, key = { it.id }) { src ->
                Row(
                    Modifier.fillMaxWidth().combinedClickable(onClick = { edit = src }, onLongClick = { edit = src }).padding(vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val ok = src.healthStatus != "error"
                    Box(Modifier.size(8.dp).clip(CircleShape).background(if (!src.active) MaterialTheme.colorScheme.outline else if (ok) Color(0xFF59A14F) else MaterialTheme.colorScheme.error))
                    Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                        Text(src.name, style = MaterialTheme.typography.bodyLarge)
                        Text(
                            buildString {
                                append(kindLabel(src.kind))
                                src.secondaryBubbleId?.let { sec -> bubbles.firstOrNull { it.id == sec }?.let { append(" · Grenzfall: auch ${it.name}") } }
                                if (!suggested) append(" · ${src.articleCount24h}/24 h")
                                if (src.transcribe) append(" · Whisper")
                                if (src.paywall != "none") append(" · Paywall ${src.paywall}")
                                if (!ok) append(" · Fehler")
                            },
                            style = MaterialTheme.typography.bodySmall,
                            color = if (ok) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error,
                        )
                    }
                    if (suggested) {
                        FilledTonalButton(onClick = { vm.updateSource(src, SourcePatch(active = true)) }) { Text("Aktivieren") }
                    } else {
                        Switch(checked = src.active, onCheckedChange = { vm.toggleSource(src) })
                    }
                }
            }
        }
        item { Spacer(Modifier.height(24.dp)) }
    }
    edit?.let { src -> SourceDialog(vm, src, bubbles, onLogin = { edit = null; onLogin(src.id) }) { edit = null } }
}

@Composable
private fun SourceDialog(vm: AppViewModel, src: Source, bubbles: List<Bubble>, onLogin: () -> Unit = {}, onDismiss: () -> Unit) {
    val ctx = LocalContext.current
    var confirmDelete by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(src.name) },
        text = {
            Column {
                Text(kindLabel(src.kind), style = MaterialTheme.typography.bodySmall)
                SourceClassification(vm, src, bubbles)
                src.lastError?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, maxLines = 3) }
                TextButton(onClick = { openUrl(ctx, src.url) }) { Text("Webseite öffnen") }
                if (src.kind == "rss") {
                    TextButton(onClick = onLogin) { Text(if (src.loginAt != null) "Abo-Login erneuern …" else "Abo-Login …") }
                    src.loginStatus?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                    if (src.paywall != "none" && src.loginAt == null) Text(
                        if (src.paywall == "hard") "Bezahlschranke: ohne Login nur Teaser" else "Teilweise Bezahlinhalte",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (src.kind != "rss") {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("Mit Whisper transkribieren")
                            Text("Wenn keine Untertitel vorhanden sind (zählt zum Tageslimit)", style = MaterialTheme.typography.bodySmall)
                        }
                        Switch(checked = src.transcribe, onCheckedChange = { vm.updateSource(src, SourcePatch(transcribe = it)); onDismiss() })
                    }
                }
                if (confirmDelete) {
                    Text("Quelle samt allen ihren Artikeln löschen?", color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp))
                }
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("Schließen") } },
        dismissButton = {
            TextButton(onClick = { if (confirmDelete) { vm.deleteSource(src); onDismiss() } else confirmDelete = true }) {
                Text(if (confirmDelete) "Endgültig löschen" else "Löschen", color = MaterialTheme.colorScheme.error)
            }
        },
    )
}


/** Einordnung einer Quelle: Haupt-Bubble (zählt in der Abdeckung) und optional zweite Bubble für Grenzfälle. */
@Composable
private fun SourceClassification(vm: AppViewModel, src: Source, bubbles: List<Bubble>) {
    var main by remember(src.id, src.bubbleId) { mutableStateOf(src.bubbleId) }
    var second by remember(src.id, src.secondaryBubbleId) { mutableStateOf(src.secondaryBubbleId) }
    Column(Modifier.padding(top = 8.dp)) {
        Text("Einordnung", style = MaterialTheme.typography.labelLarge)
        BubblePicker("Bubble", main, bubbles, allowNone = false) { id ->
            main = id!!
            if (second == id) second = null
            vm.updateSource(src, SourcePatch(bubbleId = id, secondaryBubbleId = if (src.secondaryBubbleId == id) 0 else null))
        }
        BubblePicker("Grenzfall, auch", second, bubbles.filter { it.id != main }, allowNone = true) { id ->
            second = id
            vm.updateSource(src, SourcePatch(secondaryBubbleId = id ?: 0))
        }
        Text(
            "Nicht jedes Medium passt eindeutig in eine Bubble. Die Abdeckung zählt nur die erste; eine zweite verhindert, dass deren Seite als Blindspot gilt.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun BubblePicker(label: String, selected: Int?, bubbles: List<Bubble>, allowNone: Boolean, onPick: (Int?) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Column(Modifier.padding(top = 4.dp)) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Box {
            TextButton(onClick = { open = true }, contentPadding = PaddingValues(horizontal = 0.dp, vertical = 4.dp)) {
                val b = bubbles.firstOrNull { it.id == selected }
                if (b != null) Box(Modifier.size(8.dp).clip(CircleShape).background(bubbleColor(b.color)))
                Text(b?.name ?: "keine", Modifier.padding(start = 6.dp), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                if (allowNone) DropdownMenuItem(text = { Text("keine") }, onClick = { open = false; onPick(null) })
                bubbles.forEach { b ->
                    DropdownMenuItem(
                        text = { Text(b.name) },
                        leadingIcon = { Box(Modifier.size(10.dp).clip(CircleShape).background(bubbleColor(b.color))) },
                        onClick = { open = false; onPick(b.id) },
                    )
                }
            }
        }
    }
}

@Composable
private fun AddSourcePane(vm: AppViewModel, bubbles: List<Bubble>, onAdded: () -> Unit) {
    val scope = rememberCoroutineScope()
    var url by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var found by remember { mutableStateOf<SourceDiscovery?>(null) }
    var name by remember { mutableStateOf("") }
    var bubbleId by remember { mutableStateOf<Int?>(null) }
    var type by remember { mutableStateOf("mainstream") }
    var transcribe by remember { mutableStateOf(false) }

    fun search() {
        busy = true; error = null; found = null
        scope.launch {
            vm.discoverSource(url).onSuccess { d ->
                found = d; name = d.name; transcribe = d.kind == "podcast"
            }.onFailure { error = it.message }
            busy = false
        }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
        Text("Webseite, Feed, YouTube-Kanal (auch @Name oder Video-Link) oder Podcast-Feed:", style = MaterialTheme.typography.bodyMedium)
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(
            url, { url = it }, label = { Text("URL") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Search),
            keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = { search() }),
        )
        Spacer(Modifier.height(8.dp))
        Button(onClick = ::search, enabled = url.isNotBlank() && !busy) { Text(if (busy) "Suche …" else "Feed suchen") }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
        val d = found ?: return@Column
        Spacer(Modifier.height(16.dp))
        if (d.existingSourceId != null) {
            Text("Diese Quelle ist bereits vorhanden.", color = MaterialTheme.colorScheme.error)
            return@Column
        }
        Text("${kindLabel(d.kind)} gefunden", style = MaterialTheme.typography.titleSmall)
        Text(d.feedUrl, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Spacer(Modifier.height(8.dp))
        d.preview.take(5).forEach { p ->
            Text("• ${p.title}", style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.height(12.dp))
        OutlinedTextField(name, { name = it }, label = { Text("Name") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        SectionLabel("Bubble")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            bubbles.forEach { b -> FilterChip(bubbleId == b.id, { bubbleId = b.id }, label = { Text(b.name) }) }
        }
        SectionLabel("Art")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("public" to "Öffentlich-rechtlich", "mainstream" to "Etabliert", "alternative" to "Alternativ", "primary" to "Primärquelle", "agency" to "Agentur").forEach { (k, l) ->
                FilterChip(type == k, { type = k }, label = { Text(l) })
            }
        }
        if (d.kind == "youtube" || d.kind == "podcast") {
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Mit Whisper transkribieren")
                    Text(if (d.kind == "youtube") "Nur wenn ein Video keine Untertitel hat" else "Folgen lokal auf dem Server transkribieren", style = MaterialTheme.typography.bodySmall)
                }
                Switch(transcribe, { transcribe = it })
            }
        }
        Spacer(Modifier.height(16.dp))
        Button(
            enabled = bubbleId != null && name.length >= 2 && !busy,
            onClick = {
                busy = true; error = null
                scope.launch {
                    vm.addSource(AddSourceRequest(d.feedUrl, d.kind, name, d.url, bubbleId!!, type, d.language, transcribe))
                        .onSuccess { found = null; url = ""; onAdded() }
                        .onFailure { error = it.message }
                    busy = false
                }
            },
        ) { Text("Quelle hinzufügen") }
    }
}

// ---------------------------------------------------------------- Medien-Einstellungen

@Composable
fun MediaSettingsScreen(vm: AppViewModel, onBack: () -> Unit, onYoutube: () -> Unit, onQueue: () -> Unit = {}) {
    val media by vm.media.collectAsStateWithLifecycle()
    val showImages by vm.showImages.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadMedia() }
    Scaffold(topBar = { SimpleTopBar("Bilder, Videos & Transkripte", onBack) }) { pad ->
        Column(Modifier.padding(pad).padding(horizontal = 16.dp).verticalScroll(rememberScrollState())) {
            when (val m = media) {
                Load.Loading -> CircularProgressIndicator(Modifier.padding(24.dp))
                is Load.Err -> Text(m.message, color = MaterialTheme.colorScheme.error)
                is Load.Ok -> {
                    val v = m.value
                    fun save(u: MediaSettingsUpdate) = vm.saveMedia(u)
                    val cur = MediaSettingsUpdate(v.mediaThumbs, v.whisperEnabled, v.whisperDailyMinutes, v.youtubeTranscripts, v.transcribeEveryMin, v.youtubePerRun, v.youtubeGapS)
                    SectionLabel("Bilder")
                    SwitchRow("Bilder in der App anzeigen", "Aus = Daten sparen (nur auf diesem Handy)", showImages) { vm.setShowImages(it) }
                    SwitchRow("Vorschaubilder auf dem Server laden", "Bilder werden verkleinert zwischengespeichert (30 Tage)", v.mediaThumbs) { save(cur.copy(mediaThumbs = it)) }
                    SectionLabel("YouTube")
                    val yt = v.status?.youtube
                    val state = when {
                        yt == null || !yt.cookiesPresent -> "Nicht angemeldet – Videos nur mit Titel + Beschreibung"
                        yt.state == "expired" -> "Anmeldung abgelaufen – bitte neu anmelden"
                        yt.state == "ok" -> "Angemeldet · zuletzt ok ${relativeTime(yt.lastOkAt)}"
                        else -> "Angemeldet (noch nicht geprüft)"
                    }
                    Text(state, style = MaterialTheme.typography.bodyMedium, color = if (yt?.state == "expired") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
                    yt?.error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error, maxLines = 3) }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 8.dp)) {
                        Button(onClick = onYoutube) { Text(if (yt?.cookiesPresent == true) "Neu anmelden" else "Mit Google anmelden") }
                        if (yt?.cookiesPresent == true) OutlinedButton(onClick = { vm.deleteYoutubeCookies() }) { Text("Abmelden") }
                    }
                    SwitchRow("YouTube-Transkripte", "Untertitel der Videos abrufen (gedrosselt)", v.youtubeTranscripts) { save(cur.copy(youtubeTranscripts = it)) }
                    SectionLabel("Transkription")
                    ChipLine("Takt: alle ${v.transcribeEveryMin} Min.", listOf(5, 10, 20, 30), v.transcribeEveryMin, { "$it Min." }) { save(cur.copy(transcribeEveryMin = it)) }
                    ChipLine("YouTube-Videos je Lauf: ${v.youtubePerRun}", listOf(3, 6, 12, 20), v.youtubePerRun, { "$it" }) { save(cur.copy(youtubePerRun = it)) }
                    ChipLine("Pause zwischen YouTube-Abfragen: ${v.youtubeGapS} s", listOf(0, 20, 60, 120), v.youtubeGapS, { "$it s" }) { save(cur.copy(youtubeGapS = it)) }
                    Text(
                        "YouTube bremst bei zu vielen Abfragen (Fehler 429); dann ruht YouTube bis zum nächsten Lauf. Längere Pausen helfen meist mehr als mehr Videos je Lauf.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    SectionLabel("Whisper (lokale Transkription)")
                    SwitchRow("Whisper verwenden", "Für Podcasts/Videos ohne Untertitel, läuft auf dem Server", v.whisperEnabled) { save(cur.copy(whisperEnabled = it)) }
                    val limit = if (v.whisperDailyMinutes >= 1440) "unbegrenzt" else "${v.whisperDailyMinutes} Min. Audio"
                    ChipLine("Tageslimit: $limit · heute ${v.status?.whisperMinutesToday ?: 0.0} Min.", listOf(180, 600, 1440), v.whisperDailyMinutes, { if (it >= 1440) "unbegrenzt" else "${it / 60} h" }) {
                        save(cur.copy(whisperDailyMinutes = it))
                    }
                    SectionLabel("Status (letzte 3 Tage)")
                    val t = v.status?.transcripts.orEmpty()
                    if (t.isEmpty()) Text("Noch keine Video-/Audio-Beiträge.", style = MaterialTheme.typography.bodySmall)
                    t.forEach { (kind, states) ->
                        Text(
                            "${kindLabel(kind)}: " + states.entries.joinToString(" · ") { (k, n) ->
                                "$n " + when (k) { "done" -> "fertig"; "pending" -> "wartend"; "skipped" -> "ohne Transkript"; "failed" -> "Fehler"; else -> k }
                            },
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Text("Vorschaubilder (24 h): ${v.status?.thumbs24h ?: 0}", style = MaterialTheme.typography.bodySmall)
                    val waiting = t.values.sumOf { it["pending"] ?: 0 }
                    OutlinedButton(onClick = onQueue, modifier = Modifier.padding(top = 8.dp)) { Text("Warteschlange ansehen ($waiting wartend)") }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }
}

@Composable
private fun ChipLine(title: String, options: List<Int>, value: Int, label: (Int) -> String, onPick: (Int) -> Unit) {
    Text(title, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        options.forEach { n -> FilterChip(value == n, { onPick(n) }, label = { Text(label(n)) }) }
    }
}

@Composable
private fun SwitchRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(checked, onChange)
    }
}

// ---------------------------------------------------------------- YouTube-Anmeldung

private const val LOGIN_URL = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"
// Chrome-Kennung ohne „wv“, sonst lehnt Google die Anmeldung in eingebetteten Browsern ab
private const val CHROME_UA = "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"

/** Cookies aus dem WebView als Netscape-cookies.txt (für yt-dlp). */
private fun exportCookies(): String {
    val cm = CookieManager.getInstance()
    val expiry = System.currentTimeMillis() / 1000 + 365L * 24 * 3600
    val sb = StringBuilder("# Netscape HTTP Cookie File\n")
    for ((domain, url) in listOf(".youtube.com" to "https://www.youtube.com", ".google.com" to "https://accounts.google.com")) {
        cm.getCookie(url)?.split(";")?.map { it.trim() }?.filter { it.contains('=') }?.forEach { c ->
            val name = c.substringBefore('='); val value = c.substringAfter('=')
            sb.append("$domain\tTRUE\t/\tTRUE\t$expiry\t$name\t$value\n")
        }
    }
    return sb.toString()
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun YoutubeLoginScreen(vm: AppViewModel, onBack: () -> Unit) {
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    var status by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var currentUrl by remember { mutableStateOf("") }

    fun upload(txt: String, fromWebView: Boolean) {
        busy = true; status = "Übertrage und prüfe …"
        scope.launch {
            vm.uploadYoutubeCookies(txt).onSuccess { r ->
                if (r.ok) {
                    // Sitzung im WebView beenden, damit YouTube die übertragenen Cookies nicht rotiert/ungültig macht
                    if (fromWebView) CookieManager.getInstance().removeAllCookies(null)
                    status = "✓ Angemeldet – YouTube-Transkripte sind aktiv."
                } else status = "✗ ${r.error ?: "Prüfung fehlgeschlagen"}"
            }.onFailure { status = "✗ ${it.message}" }
            busy = false
        }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri ?: return@rememberLauncherForActivityResult
        val txt = runCatching { ctx.contentResolver.openInputStream(uri)?.bufferedReader()?.readText() }.getOrNull()
        if (txt.isNullOrBlank()) status = "Datei konnte nicht gelesen werden" else upload(txt, false)
    }

    Scaffold(topBar = { SimpleTopBar("YouTube-Anmeldung", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            Column(Modifier.padding(horizontal = 12.dp, vertical = 6.dp)) {
                Text(
                    "Mit einem Google-Konto anmelden (am besten ein Zweitkonto). Danach „Übertragen“ tippen: Die Anmeldung wird an deinen Server übergeben und dort nur für Untertitel-Abrufe genutzt.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                    Button(onClick = { upload(exportCookies(), true) }, enabled = !busy && currentUrl.contains("youtube.com")) { Text("Übertragen") }
                    TextButton(onClick = { pick.launch(arrayOf("text/plain", "*/*")) }, enabled = !busy) { Text("cookies.txt-Datei …") }
                }
                status?.let { Text(it, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp)) }
            }
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { c ->
                    WebView(c).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.userAgentString = CHROME_UA
                        if (WebViewFeature.isFeatureSupported(WebViewFeature.REQUESTED_WITH_HEADER_ALLOW_LIST)) {
                            WebSettingsCompat.setRequestedWithHeaderOriginAllowList(settings, emptySet())
                        }
                        CookieManager.getInstance().setAcceptCookie(true)
                        CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                        webViewClient = object : WebViewClient() {
                            override fun onPageFinished(view: WebView?, url: String?) { currentUrl = url ?: "" }
                        }
                        loadUrl(LOGIN_URL)
                    }
                },
            )
        }
    }
}

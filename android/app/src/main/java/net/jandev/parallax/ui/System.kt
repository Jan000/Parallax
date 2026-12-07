package net.jandev.parallax.ui

import android.annotation.SuppressLint
import android.webkit.CookieManager
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import kotlinx.coroutines.launch
import net.jandev.parallax.data.SystemSettings
import net.jandev.parallax.data.SystemStatus
import java.util.Locale

private fun bytes(b: Long): String = when {
    b >= 1L shl 30 -> String.format(Locale.GERMANY, "%.1f GB", b / (1L shl 30).toDouble())
    b >= 1L shl 20 -> String.format(Locale.GERMANY, "%.0f MB", b / (1L shl 20).toDouble())
    else -> String.format(Locale.GERMANY, "%.0f KB", b / 1024.0)
}

private val TASK_NAMES = mapOf(
    "rank_top" to "Top-Storys", "enrich_cluster" to "Anreichern/Clustern", "process_articles" to "Artikel verarbeiten", "fetch_feeds" to "Feeds abrufen",
    "run_topic_analysis" to "Themen-Analyse", "run_dossier_update" to "Dossier-Update", "transcribe" to "Transkription", "run_briefing" to "Briefing",
)

@Composable
fun SystemScreen(vm: AppViewModel, onBack: () -> Unit) {
    val state by vm.system.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadSystem() }
    Scaffold(topBar = { SimpleTopBar("System & Daten", onBack) { IconButton(onClick = vm::loadSystem) { Icon(Icons.Filled.Refresh, "Aktualisieren") } } }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> SystemBody(vm, s.value)
            }
        }
    }
}

@Composable
private fun InfoCard(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth().padding(top = 10.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Column(Modifier.padding(12.dp)) {
            Text(title, style = MaterialTheme.typography.titleSmall)
            content()
        }
    }
}

@Composable
private fun Line(text: String, error: Boolean = false) = Text(
    text, style = MaterialTheme.typography.bodySmall,
    color = if (error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
)

@Composable
private fun SystemBody(vm: AppViewModel, st: SystemStatus) {
    val scope = rememberCoroutineScope()
    var msg by remember { mutableStateOf<String?>(null) }
    val c = st.counts
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 4.dp)) {
        InfoCard("Datenbank") {
            Line("${bytes(st.databaseBytes)} · ${c["articles"] ?: 0} Artikel (${c["fulltexts"] ?: 0} mit Volltext) · ${c["stories_active"] ?: 0} aktive Storys")
            Line("${c["articles_24h"] ?: 0} neue Artikel in 24 Std. · zuletzt ${st.lastArticleAt?.let { relativeTime(it) } ?: "–"}")
            Line("${c["analyses"] ?: 0} Analysen · ${c["dossiers"] ?: 0} Dossiers · ${c["briefings"] ?: 0} Briefings · ${c["chats"] ?: 0} Gespräche")
        }
        InfoCard("Hintergrund-Jobs") {
            st.queues.forEach { q -> Line("${q.queue}: ${q.todo} wartend · ${q.doing} laufend · ${q.failed} fehlgeschlagen (gesamt)") }
            if (st.failed24h.isEmpty()) Line("Keine Fehler in den letzten 24 Stunden")
            st.failed24h.forEach { f -> Line("✗ ${TASK_NAMES[f.task.substringAfterLast('.')] ?: f.task.substringAfterLast('.')}: ${f.n}× · zuletzt ${f.at?.let { relativeTime(it) } ?: ""}", error = true) }
        }
        InfoCard("Quellen mit Problemen") {
            if (st.sourceProblems.isEmpty()) Line("Alle aktiven Quellen werden abgerufen")
            st.sourceProblems.forEach { p -> Line("✗ ${p.name}${p.errors?.let { " ($it× in Folge)" } ?: ""}: ${p.error?.take(120) ?: ""}", error = true) }
        }
        if (st.fulltextByBubble.isNotEmpty()) InfoCard("Volltexte (7 Tage)") {
            Line(st.fulltextByBubble.joinToString(" · ") { "${it.bubble} ${it.percent} %" })
            if (st.fulltextProblems.isEmpty()) Line("Alle Quellen liefern überwiegend Volltexte")
            st.fulltextProblems.forEach { p ->
                Line("${p.name}: ${p.percent} % von ${p.articles}${p.reason?.let { " · ${extractReason(it)}" } ?: ""}", error = p.percent < 20)
            }
        }
        InfoCard("Speicher") {
            Line("Vorschaubilder ${bytes(st.mediaBytes["thumbs"] ?: 0)} · Transkriptions-Arbeitsdateien ${bytes(st.mediaBytes["work"] ?: 0)}")
            Line("Platte: ${bytes(st.disk.free)} frei von ${bytes(st.disk.total)}")
        }
        InfoCard("Backups") {
            val b = st.backup
            if (!b.available) Line("Backup-Verzeichnis nicht eingebunden", error = true)
            b.last?.let { l ->
                Line(
                    (if (l.status == "ok") "✓ Letztes Backup " else "✗ Backup fehlgeschlagen ") + (l.at?.let { absoluteTime(it) } ?: "") +
                        (if (l.status == "ok") " · ${bytes(l.bytes)} · ${l.seconds} s" else " · ${l.error ?: ""}"),
                    error = l.status != "ok",
                )
            } ?: Line("Noch kein Backup")
            Line("${b.count} Backups gespeichert (${bytes(b.bytes)}) · täglich um ${st.settings.backupHour} Uhr · ${st.settings.backupKeepDays} Tage aufbewahrt")
            OutlinedButton(
                onClick = { scope.launch { msg = vm.backupNow().fold({ "Backup angefordert – startet innerhalb einer Minute" }, { "Fehler: ${it.message}" }) } },
                enabled = b.available && !b.pending, modifier = Modifier.padding(top = 6.dp),
            ) { Text(if (b.pending) "Backup läuft gleich …" else "Jetzt sichern") }
        }
        InfoCard("Datenaufbewahrung") {
            Line(st.retention.lastStatus?.let { "Zuletzt ${st.retention.lastRunAt?.let { t -> relativeTime(t) } ?: ""}: $it" } ?: "Läuft täglich um 4:40 Uhr")
        }
        RetentionForm(vm, st.settings) { msg = it }
        msg?.let { Text(it, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(vertical = 8.dp)) }
    }
}

@Composable
private fun RetentionForm(vm: AppViewModel, init: SystemSettings, onMsg: (String) -> Unit) {
    val scope = rememberCoroutineScope()
    var hour by rememberSaveable { mutableStateOf(init.backupHour.toString()) }
    var keep by rememberSaveable { mutableStateOf(init.backupKeepDays.toString()) }
    var fulltext by rememberSaveable { mutableStateOf(init.fulltextDays.toString()) }
    var briefings by rememberSaveable { mutableStateOf(init.briefingsDays.toString()) }
    var jobs by rememberSaveable { mutableStateOf(init.jobsDays.toString()) }
    SectionLabel("Fristen")
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        NumField("Backup um (Uhr)", hour, Modifier.weight(1f), decimal = false) { hour = it }
        NumField("Backups (Tage)", keep, Modifier.weight(1f), decimal = false) { keep = it }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
        NumField("Volltexte (Tage)", fulltext, Modifier.weight(1f), decimal = false) { fulltext = it }
        NumField("Briefings (Tage)", briefings, Modifier.weight(1f), decimal = false) { briefings = it }
        NumField("Jobs (Tage)", jobs, Modifier.weight(1f), decimal = false) { jobs = it }
    }
    Text(
        "Volltexte älterer Artikel werden geleert (0 = nie). Titel, Teaser, Story-Zuordnung und Analysen bleiben erhalten.",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp),
    )
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 12.dp)) {
        Button(onClick = {
            scope.launch {
                val v = SystemSettings(
                    hour.toIntOrNull()?.coerceIn(0, 23) ?: 3, keep.toIntOrNull()?.coerceIn(1, 365) ?: 14,
                    fulltext.toIntOrNull()?.coerceIn(0, 3650) ?: 180, briefings.toIntOrNull()?.coerceIn(0, 3650) ?: 90, jobs.toIntOrNull()?.coerceIn(1, 365) ?: 14,
                )
                onMsg(vm.saveSystemSettings(v).fold({ "Gespeichert" }, { "Fehler: ${it.message}" }))
            }
        }) { Text("Speichern") }
        OutlinedButton(onClick = {
            scope.launch {
                onMsg(vm.retentionNow().fold({ r -> "Aufgeräumt: ${r.fulltexts} Volltexte, ${r.briefings} Briefings, ${r.jobs} Jobs" }, { "Fehler: ${it.message}" }))
            }
        }) { Text("Jetzt aufräumen") }
    }
}

val BellIcon = androidx.compose.ui.graphics.vector.ImageVector.Builder("Bell", 24.dp, 24.dp, 24f, 24f).addPath(
    androidx.compose.ui.graphics.vector.addPathNodes("M12,22c1.1,0 2,-0.9 2,-2h-4c0,1.1 0.89,2 2,2zM18,16v-5c0,-3.07 -1.64,-5.64 -4.5,-6.32V4c0,-0.83 -0.67,-1.5 -1.5,-1.5s-1.5,0.67 -1.5,1.5v0.68C7.63,5.36 6,7.92 6,11v5l-2,2v1h16v-1l-2,-2z"),
    fill = androidx.compose.ui.graphics.SolidColor(androidx.compose.ui.graphics.Color.Black),
).build()
val BellOffIcon = androidx.compose.ui.graphics.vector.ImageVector.Builder("BellOutline", 24.dp, 24.dp, 24f, 24f).addPath(
    androidx.compose.ui.graphics.vector.addPathNodes("M12,22c1.1,0 2,-0.9 2,-2h-4c0,1.1 0.9,2 2,2zM18,16v-5c0,-3.07 -1.63,-5.64 -4.5,-6.32V4c0,-0.83 -0.67,-1.5 -1.5,-1.5s-1.5,0.67 -1.5,1.5v0.68C7.64,5.36 6,7.92 6,11v5l-2,2v1h16v-1l-2,-2zM16,17H8v-6c0,-2.48 1.51,-4.5 4,-4.5s4,2.02 4,4.5v6z"),
    fill = androidx.compose.ui.graphics.SolidColor(androidx.compose.ui.graphics.Color.Black),
).build()

// ---------------------------------------------------------------- Abo-Login je Quelle

private const val CHROME_UA_LOGIN = "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"

/** Cookies der Seite (Domain und Hauptdomain) als Netscape-cookies.txt. */
private fun exportSiteCookies(url: String): String {
    val host = android.net.Uri.parse(url).host ?: return ""
    val base = host.split('.').takeLast(2).joinToString(".")
    val cm = CookieManager.getInstance()
    cm.flush()
    val expiry = System.currentTimeMillis() / 1000 + 365L * 24 * 3600
    val sb = StringBuilder("# Netscape HTTP Cookie File\n")
    val seen = mutableSetOf<String>()
    for (u in listOf("https://$host", "https://www.$base", "https://$base")) {
        cm.getCookie(u)?.split(";")?.map { it.trim() }?.filter { it.contains('=') }?.forEach { c ->
            val name = c.substringBefore('='); val value = c.substringAfter('=')
            if (seen.add(name)) sb.append(".$base\tTRUE\t/\tTRUE\t$expiry\t$name\t$value\n")
        }
    }
    return sb.toString()
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun SourceLoginScreen(vm: AppViewModel, sourceId: Int, onBack: () -> Unit) {
    val sources by vm.sources.collectAsStateWithLifecycle()
    val src = (sources as? Load.Ok)?.value?.firstOrNull { it.id == sourceId }
    val scope = rememberCoroutineScope()
    var status by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    Scaffold(topBar = { SimpleTopBar("Abo-Login: ${src?.name ?: ""}", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            if (src == null) { Text("Quelle nicht gefunden", Modifier.padding(16.dp)); return@Column }
            Column(Modifier.padding(horizontal = 12.dp, vertical = 6.dp)) {
                Text(
                    "Mit deinem Abo-Konto anmelden, dann „Übertragen“ tippen. Der Server nutzt die Anmeldung nur, um Volltexte dieser Quelle abzurufen, und prüft sie sofort an einem aktuellen Artikel.",
                    style = MaterialTheme.typography.bodySmall,
                )
                src.loginStatus?.let { Text("Bisher: $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(top = 6.dp)) {
                    Button(onClick = {
                        busy = true; status = "Übertrage und prüfe …"
                        scope.launch {
                            vm.uploadSourceLogin(src.id, exportSiteCookies(src.url)).onSuccess { status = it.loginStatus ?: "Gespeichert" }
                                .onFailure { status = "✗ ${it.message}" }
                            busy = false
                        }
                    }, enabled = !busy) { Text("Übertragen") }
                    if (src.loginAt != null) TextButton(onClick = { vm.deleteSourceLogin(src.id); status = "Login entfernt" }, enabled = !busy) { Text("Login entfernen") }
                }
                status?.let { Text(it, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp)) }
            }
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { c ->
                    WebView(c).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.userAgentString = CHROME_UA_LOGIN
                        if (WebViewFeature.isFeatureSupported(WebViewFeature.REQUESTED_WITH_HEADER_ALLOW_LIST)) {
                            WebSettingsCompat.setRequestedWithHeaderOriginAllowList(settings, emptySet())
                        }
                        CookieManager.getInstance().setAcceptCookie(true)
                        CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                        webViewClient = WebViewClient()
                        loadUrl(src.url)
                    }
                },
            )
        }
    }
}


/** Grund, warum kein Volltext vorliegt (articles.extract_status). */
private fun extractReason(code: String): String = when {
    code == "teaser" -> "nur Teaser/Paywall-Auszug"
    code == "paywall" -> "Paywall"
    code == "consent" -> "Zustimmungsseite statt Artikel"
    code == "skipped" -> "Abruf ausgeschaltet"
    code == "error" -> "Abruf fehlgeschlagen"
    code == "http_403" -> "Abruf gesperrt (HTTP 403)"
    code.startsWith("http_") -> "HTTP ${code.removePrefix("http_")}"
    else -> code
}

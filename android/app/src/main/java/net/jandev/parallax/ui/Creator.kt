package net.jandev.parallax.ui

import android.content.ClipData
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlinx.coroutines.launch
import net.jandev.parallax.data.CreatorIn
import net.jandev.parallax.data.CreatorOut
import net.jandev.parallax.data.CreatorPreview
import net.jandev.parallax.data.ServerAuth

private val STATUS_COLOR = mapOf("belegt" to Color(0xFF5DAE6B), "umstritten" to Color(0xFFE0A23A), "unklar" to Color(0xFF9696A0), "meinung" to Color(0xFF788CDC))

/** Videolängen (Sekunden): Kurzform für TikTok/Reels/Shorts, ab 3 Minuten Langform mit Kapiteln (YouTube). */
private val LENGTHS = listOf(30, 60, 90, 180, 300, 600, 900, 1200)

private fun lengthLabel(s: Int) = if (s < 120) "$s s" else "${s / 60} Min"

/** Creator-Modus: Sprechskript von 30 s bis 20 Minuten, Faktenkarten als Bilder, Quellenblock, Neutralitätscheck eines eigenen Skripts. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CreatorScreen(vm: AppViewModel, kind: String, refId: Long, onBack: () -> Unit, initial: CreatorOut? = null) {
    val ctx = LocalContext.current
    val clipboard = LocalClipboard.current
    val scope = rememberCoroutineScope()
    var seconds by rememberSaveable { mutableStateOf(60) }
    var tone by rememberSaveable { mutableStateOf("sachlich") }
    var own by rememberSaveable { mutableStateOf("") }
    var checkOwn by rememberSaveable { mutableStateOf(false) }
    var preview by remember { mutableStateOf<CreatorPreview?>(null) }
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var out by remember { mutableStateOf(initial) }
    var withSources by rememberSaveable { mutableStateOf(false) }
    var profile by remember { mutableStateOf<net.jandev.parallax.data.CreatorSettings?>(null) }
    var showProfile by remember { mutableStateOf(false) }
    var fmt by rememberSaveable { mutableStateOf<String?>(null) }
    var deck by remember { mutableStateOf<net.jandev.parallax.data.CreatorDeck?>(null) }
    var sharing by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var prompter by remember { mutableStateOf(false) }
    var revising by remember { mutableStateOf<String?>(null) }
    fun revise(id: Long, target: String, action: String) {
        if (revising != null) return
        revising = target
        scope.launch {
            vm.creatorRevise(id, target, action).onSuccess {
                out = it
                if (action == "belegen") it.result?.lastRevision?.note?.takeIf { n -> n.isNotBlank() }?.let { n ->
                    android.widget.Toast.makeText(ctx, n, android.widget.Toast.LENGTH_LONG).show()
                }
            }
                .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
            revising = null
        }
    }
    fun save(id: Long, body: net.jandev.parallax.data.CreatorEditIn) = scope.launch {
        vm.creatorEdit(id, body).onSuccess { out = it }.onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
    }
    LaunchedEffect(Unit) {
        vm.creatorSettings().onSuccess { p ->
            if (profile == null && out == null) { seconds = p.creatorSeconds; tone = p.creatorTone }
            profile = p
            if (fmt == null) fmt = p.creatorFormat
        }
    }
    fun req(model: String?, override: Boolean) = CreatorIn(kind, refId, seconds, tone, own.trim().takeIf { checkOwn && it.isNotEmpty() }, model, override)
    LaunchedEffect(kind, refId) { vm.creatorHistory(kind, refId).onSuccess { h -> if (out == null) out = h.firstOrNull() } }
    // Belegprüfung läuft im Hintergrund: Ergebnis nachladen, bis sie fertig ist (höchstens ca. 3 Minuten)
    val checkPending = out?.result?.check?.status == "pending"
    LaunchedEffect(out?.id, checkPending) {
        val id = out?.id ?: return@LaunchedEffect
        var n = 0
        while (checkPending && n++ < 60) {
            kotlinx.coroutines.delay(3000)
            vm.creatorGet(id).onSuccess { if (it.result?.check?.status != "pending") { out = it; return@LaunchedEffect } }
        }
    }
    LaunchedEffect(seconds, tone, checkOwn) {
        preview = null; error = null
        vm.creatorPreview(req(null, false)).onSuccess { preview = it; error = null }.onFailure { error = it.message }
    }
    fun copy(label: String, text: String) = scope.launch {
        clipboard.setClipEntry(androidx.compose.ui.platform.ClipEntry(ClipData.newPlainText(label, text)))
        android.widget.Toast.makeText(ctx, "$label kopiert", android.widget.Toast.LENGTH_SHORT).show()
    }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    if (showProfile) profile?.let { p ->
        CreatorProfileDialog(p, onDismiss = { showProfile = false }) { np ->
            scope.launch {
                vm.saveCreatorSettings(np).onSuccess { profile = it; fmt = it.creatorFormat; showProfile = false; deck = null }
                    .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
            }
        }
    }
    Scaffold(topBar = {
        SimpleTopBar("Für Video aufbereiten", onBack) {
            TextButton(onClick = { showProfile = true }, enabled = profile != null) { Text("Profil") }
        }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            Text("Skript, Faktenkarten und Quellen für Shorts oder lange YouTube-Videos – nur aus belegtem Material, neutral und spannend erzählt.",
                style = MaterialTheme.typography.bodySmall, color = muted)
            Text("Länge", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 12.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                (LENGTHS + listOf(seconds).filter { it !in LENGTHS }).sorted().forEach { s ->
                    FilterChip(seconds == s, { seconds = s }, label = { Text(lengthLabel(s)) })
                }
            }
            if (seconds >= 150) Text("Langes Video: erst ein Exposé mit Kapiteln, dann jedes Kapitel einzeln – inklusive Auszügen aus den Originalartikeln. Dauert 2–5 Minuten.",
                style = MaterialTheme.typography.bodySmall, color = muted)
            Text("Ton", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("sachlich" to "Sachlich", "locker" to "Locker", "jung" to "Jung").forEach { (k, l) -> FilterChip(tone == k, { tone = k }, label = { Text(l) }) }
            }
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Eigenes Skript prüfen", style = MaterialTheme.typography.bodyMedium)
                    Text("Neutralitäts- und Belegcheck mit Verbesserungsvorschlägen", style = MaterialTheme.typography.bodySmall, color = muted)
                }
                Switch(checkOwn, { checkOwn = it })
            }
            if (checkOwn) OutlinedTextField(own, { own = it }, Modifier.fillMaxWidth(), label = { Text("Dein Skript") }, minLines = 4)

            Spacer(Modifier.height(8.dp))
            val p = preview
            when {
                error != null -> {
                    Text(error!!, color = MaterialTheme.colorScheme.error)
                    // Budget-Sperre: bewusst trotzdem erstellen (Guthaben prüft der Server weiterhin)
                    if (p != null && !busy && isBudgetBlock(error)) OverBudgetButton(
                        "Trotz Budget erstellen",
                        "Das Budget reicht für dieses Video nicht. Trotzdem erstellen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.",
                    ) {
                        busy = true; error = null
                        scope.launch {
                            vm.creatorCreate(req(selected ?: p.defaultModel, true)).onSuccess { out = it }.onFailure { error = it.message }
                            busy = false
                        }
                    }
                }
                p == null -> CircularProgressIndicator(Modifier.padding(8.dp))
                else -> {
                    val sel = selected ?: p.defaultModel
                    Text("Material: ${p.title} · ${p.sources} Quellen" + (if (p.long) " · ${p.chapters} Kapitel geplant" else ""),
                        style = MaterialTheme.typography.bodySmall, color = muted)
                    if (p.materialThin) Text("Das Material ist für diese Länge eher dünn – das Video wird vermutlich kürzer (es wird nichts aufgefüllt).",
                        style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A))
                    p.basis.forEach { b -> CreatorBasisStamp(b) }
                    ModelQuotePicker(p.quotes, sel, p.defaultModel) { selected = it }
                    StartAnalysisButton(p.quotes.firstOrNull { it.model == sel }, p.apiKeyConfigured, busy = busy, verb = "erstellen", busyLabel = "Erstelle …") { override ->
                        busy = true; error = null
                        scope.launch {
                            vm.creatorCreate(req(sel, override)).onSuccess { out = it }.onFailure { error = it.message }
                            busy = false
                        }
                    }
                }
            }
            if (busy) Text(if (seconds >= 150) "Erstelle Exposé und Kapitel … (2–5 Minuten)" else "Erstelle Skript und Karten … (ca. 30 Sekunden)",
                style = MaterialTheme.typography.bodySmall, color = muted)

            val r = out?.result ?: return@Column
            val o = out!!
            Text(r.title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(top = 20.dp))
            if (r.titleVariants.isNotEmpty()) VariantRow("Andere Titel", r.titleVariants) { v ->
                save(o.id, editOf(r).copy(title = v, titleVariants = r.titleVariants.map { if (it == v) r.title else it }))
            }
            Text("${r.words} Wörter · ca. ${if (r.secondsEst >= 120) "${r.secondsEst / 60}:%02d Min".format(r.secondsEst % 60) else "${r.secondsEst} s"}" +
                (if (r.chapters.isNotEmpty()) " · ${r.chapters.size} Kapitel" else "") + " · ${modelName(o.model ?: "")} · ${euro(o.costEur + (r.check?.costEur ?: 0.0), 3)}" +
                (if (r.shortened) " · automatisch gekürzt" else ""), style = MaterialTheme.typography.bodySmall, color = muted)
            r.stand?.let { Text("Stand des Materials: ${absoluteTime(it)}", style = MaterialTheme.typography.bodySmall, color = muted) }
            CheckBanner(r.check)
            if (r.check?.status == "budget") OverBudgetButton(
                "Trotz Budget prüfen (< 1 Cent)",
                "Das Tagesbudget der Belegprüfung ist erreicht. Skript und Karten trotzdem prüfen? Die Kosten werden normal verbucht.",
            ) { scope.launch { vm.creatorRecheck(o.id, r.editedAt != null, overrideBudget = true).onSuccess { out = it }.onFailure { error = it.message } } }
            if (r.check?.status == "stale" || (r.editedAt != null && r.check?.status != "pending")) {
                OutlinedButton(onClick = {
                    scope.launch { vm.creatorRecheck(o.id, true).onSuccess { out = it }.onFailure { error = it.message } }
                }, modifier = Modifier.padding(top = 4.dp)) { Text("Meine Fassung prüfen (Belege + Neutralität, < 1 Cent)") }
            }
            PublishRow(o) { st -> scope.launch { vm.creatorStatus(o.id, st).onSuccess { out = it } } }
            o.freshness?.takeIf { it.outdated.isNotEmpty() }?.let { fr -> OutdatedCard(fr) { l, txt -> copy(l, txt) } }
            if (prompter) Teleprompter(r) { prompter = false }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                androidx.compose.material3.Button(onClick = { prompter = true }) { Text("Teleprompter") }
                OutlinedButton(onClick = { vm.listenText(r.title, r.script) }) { Text("Probe hören") }
                if (!editing) OutlinedButton(onClick = { editing = true }) { Text("Bearbeiten") }
            }

            if (r.neutrality.isNotEmpty()) {
                SectionLabel("Hinweise zur Neutralität")
                r.neutrality.forEach { i ->
                    Column(Modifier.padding(vertical = 6.dp)) {
                        Text("„${i.quote}“", style = MaterialTheme.typography.bodyMedium, color = Color(0xFFE5675C))
                        Text(i.problem, style = MaterialTheme.typography.bodySmall)
                        Text("Besser: ${i.suggestion}", style = MaterialTheme.typography.bodySmall, color = Color(0xFF5DAE6B))
                    }
                }
            }

            if (editing) {
                SectionLabel("Eigene Fassung")
                CreatorEditor(r, saving, onCancel = { editing = false }) { body ->
                    saving = true
                    scope.launch {
                        vm.creatorEdit(o.id, body).onSuccess { out = it; editing = false }.onFailure { error = it.message }
                        saving = false
                    }
                }
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                return@Column
            }
            SectionLabel("Sprechskript")
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Quellen im Text", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                Switch(withSources, { withSources = it })
            }
            val script = if (withSources) r.scriptWithSources else r.script
            if (r.segments.isEmpty()) SelectionContainer { Text(script, style = MaterialTheme.typography.bodyLarge) }
            else Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Tippen auf einen Abschnitt: kürzer, einfacher, mit Gegenposition (Haiku, < 1 Cent) oder löschen. Nicht voll belegte Abschnitte: „Mit Quellen neu belegen“ (liest die Quelltexte, prüft danach neu, wenige Cent). Eigene Abschnitte über „Bearbeiten“.",
                    style = MaterialTheme.typography.bodySmall, color = muted)
                if (r.hook.isNotBlank()) RevisablePart(r.hook, null, revising == "hook", HOOK_ACTIONS, locked = revising != null) { a -> revise(o.id, "hook", a) }
                if (r.hookVariants.isNotEmpty()) VariantRow("Andere Einstiege", r.hookVariants) { v ->
                    save(o.id, editOf(r).copy(hook = v, hookVariants = r.hookVariants.map { if (it == v) r.hook else it }))
                }
                r.segments.forEachIndexed { i, seg ->
                    val ch = seg.chapter
                    if (ch != null && (i == 0 || r.segments[i - 1].chapter != ch)) r.chapters.getOrNull(ch)?.let { c ->
                        Column(Modifier.padding(top = 10.dp)) {
                            Text("Kapitel ${ch + 1}: ${c.title}", style = MaterialTheme.typography.titleMedium)
                            if (c.question.isNotBlank()) Text(c.question, style = MaterialTheme.typography.bodySmall, color = muted)
                        }
                    }
                    val chk = r.check?.segments?.getOrNull(i)
                    val src = if (withSources) seg.refs.mapNotNull { r.sources[it]?.name }.distinct().joinToString(", ").takeIf { it.isNotEmpty() }?.let { " [$it]" } ?: "" else ""
                    val acts = (if (chk != null && chk.verdict != "belegt") listOf("belegen" to "Mit Quellen neu belegen") else emptyList()) +
                        SEG_ACTIONS + ("loeschen" to "Abschnitt löschen")
                    RevisablePart(seg.text + src, chk, revising == "seg:$i", acts, locked = revising != null) { a ->
                        if (a == "loeschen") save(o.id, editOf(r).let { e -> e.copy(segments = e.segments.filterIndexed { j, _ -> j != i }) })
                        else revise(o.id, "seg:$i", a)
                    }
                }
                if (r.outro.isNotBlank()) RevisablePart(r.outro, null, revising == "outro", SEG_ACTIONS.take(2), locked = revising != null) { a -> revise(o.id, "outro", a) }
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Ganzes Skript:", style = MaterialTheme.typography.labelMedium, color = muted, modifier = Modifier.align(Alignment.CenterVertically))
                    SEG_ACTIONS.forEach { (k, l) ->
                        androidx.compose.material3.AssistChip(onClick = { revise(o.id, "all", k) }, enabled = revising == null, label = { Text(l) })
                    }
                }
                if (revising != null) Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(Modifier.height(16.dp).width(16.dp), strokeWidth = 2.dp)
                    Text("  Überarbeite …", style = MaterialTheme.typography.bodySmall, color = muted)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                OutlinedButton(onClick = { copy("Skript", script) }) { Text("Kopieren") }
                OutlinedButton(onClick = { shareText(ctx, r.title, script) }) { Text("Teilen") }
            }
            if (r.missingChapters.isNotEmpty()) Text("Nicht erzeugt: " + r.missingChapters.joinToString(", "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            if (r.caveat.isNotBlank()) {
                Text("Vorsicht: ${r.caveat}", style = MaterialTheme.typography.bodySmall, color = Color(0xFFE0A23A), modifier = Modifier.padding(top = 8.dp))
            }

            SectionLabel("Faktenkarten")
            val f = fmt ?: "9x16"
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FORMATS.forEach { (k, l) -> FilterChip(f == k, { fmt = k }, label = { Text(l) }) }
            }
            Text(FORMAT_HINT[f] ?: "", style = MaterialTheme.typography.bodySmall, color = muted)
            LaunchedEffect(o.id, f, r.editedAt) { deck = null; vm.creatorDeck(o.id, f).onSuccess { deck = it } }
            val ver = "&r=2" + (r.editedAt?.let { "&v=" + it.filter(Char::isDigit) } ?: "")  // r = Kartenversion (Cache der App)
            val dk = deck
            if (dk == null) CircularProgressIndicator(Modifier.padding(8.dp))
            else {
                val ratio = if (f == "4x5") 1080f / 1350f else 1080f / 1920f
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 8.dp)) {
                    itemsIndexed(dk.slides) { _, sl ->
                        val path = "/creator/${o.id}/slide/${sl.n}.png?fmt=$f$ver"
                        Column(Modifier.width(140.dp)) {
                            AsyncImage(
                                model = ServerAuth.url(path), contentDescription = sl.alt, contentScale = ContentScale.Fit,
                                modifier = Modifier.fillMaxWidth().aspectRatio(ratio).clip(RoundedCornerShape(8.dp))
                                    .background(if (f == "overlay") Color(0xFF3A4A5A) else Color.Transparent).clickable {
                                        scope.launch {
                                            runCatching { vm.exportPdf(path) }
                                                .onSuccess { (n, b) -> shareImage(ctx, n, b, r.title) }
                                                .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
                                        }
                                    },
                            )
                            Text(SLIDE_LABEL[sl.type] ?: (sl.status ?: ""), style = MaterialTheme.typography.labelSmall,
                                color = STATUS_COLOR[sl.status] ?: muted)
                            sl.card?.let { r.check?.cards?.getOrNull(it) }?.takeIf { it.verdict != "belegt" }?.let { ck ->
                                Text("⚠ ${VERDICT_LABEL[ck.verdict] ?: ck.verdict}" + (ck.note?.let { ": $it" } ?: ""), style = MaterialTheme.typography.labelSmall,
                                    color = Amber2, maxLines = 4)
                            }
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    androidx.compose.material3.Button(enabled = !sharing, onClick = {
                        sharing = true
                        scope.launch {
                            runCatching { dk.slides.map { vm.exportPdf("/creator/${o.id}/slide/${it.n}.png?fmt=$f") } }
                                .onSuccess { shareImages(ctx, it, r.title) }
                                .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
                            sharing = false
                        }
                    }) { Text(if (sharing) "Lade …" else "Alle ${dk.slides.size} teilen") }
                    OutlinedButton(onClick = { copy("Alt-Texte", dk.slides.joinToString("\n\n") { "${it.n}. ${it.alt}" }) }) { Text("Alt-Texte") }
                }
                Text("Tippen teilt eine einzelne Karte. Alt-Texte: Bildbeschreibungen für Screenreader (Instagram → Erweiterte Einstellungen).",
                    style = MaterialTheme.typography.bodySmall, color = muted, modifier = Modifier.padding(top = 4.dp))
            }

            SectionLabel("Animiertes Video")
            CreatorVideoSection(vm, o, r, when (profile?.creatorVoice) { "kerstin" -> "Kerstin"; else -> "Thorsten" }) { out = it }

            if (r.plan.isNotEmpty()) {
                SectionLabel("Ablaufplan")
                CreatorPlan(r)
                OutlinedButton(onClick = {
                    scope.launch {
                        runCatching { vm.exportPdf("/creator/${o.id}/subtitles.srt") }
                            .onSuccess { (n, b) -> shareFile(ctx, n, b, "application/x-subrip", r.title) }
                            .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
                    }
                }, modifier = Modifier.padding(top = 6.dp)) { Text("Untertitel (SRT) teilen") }
                Text("Für CapCut, Premiere & Co.; Zeiten geschätzt – nach dem Import an die Aufnahme anpassen.",
                    style = MaterialTheme.typography.bodySmall, color = muted)
            }

            SectionLabel("Beschreibung & Kommentar")
            if (r.platforms != null) CreatorPlatformTexts(r) { l, txt -> copy(l, txt) }
            else {
                SelectionContainer { Text(r.description, style = MaterialTheme.typography.bodySmall) }
                OutlinedButton(onClick = { copy("Beschreibung", r.description) }) { Text("Kopieren") }
            }
            Text("KI-gestützt aus geprüftem Material erstellt – vor dem Veröffentlichen gegenlesen.", style = MaterialTheme.typography.labelSmall, color = muted,
                modifier = Modifier.padding(vertical = 16.dp))
        }
    }
}

private val Amber2 = Color(0xFFE0A23A)
private val FORMATS = listOf("9x16" to "9:16", "4x5" to "4:5", "overlay" to "Overlay")
private val FORMAT_HINT = mapOf(
    "9x16" to "TikTok, Reels, Shorts, Storys – Text bleibt außerhalb der Bedienelemente",
    "4x5" to "Instagram-Feed und Carousel",
    "overlay" to "Transparent zum Einblenden im Videoschnitt (z. B. CapCut)",
)
private val SLIDE_LABEL = mapOf("cover" to "Titel", "verdict" to "Einordnung", "end" to "Abschluss")
private val ACCENTS = listOf("#E0A23A", "#5DAE6B", "#4A90D9", "#9B7BE0", "#E5675C", "#3FB8AF")

/** Creator-Profil: Handle und Akzentfarbe auf den Karten, Standard für Format, Ton und Länge. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CreatorProfileDialog(p: net.jandev.parallax.data.CreatorSettings, onDismiss: () -> Unit, onSave: (net.jandev.parallax.data.CreatorSettings) -> Unit) {
    var handle by remember { mutableStateOf(p.creatorHandle) }
    var accent by remember { mutableStateOf(p.creatorAccent) }
    var format by remember { mutableStateOf(p.creatorFormat) }
    var tone by remember { mutableStateOf(p.creatorTone) }
    var secs by remember { mutableStateOf(p.creatorSeconds) }
    var voice by remember { mutableStateOf(p.creatorVoice) }
    var rate by remember { mutableStateOf(p.creatorSpeechRate) }
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Creator-Profil") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedTextField(handle, { handle = it.take(60) }, label = { Text("Name oder @Handle auf den Karten") }, singleLine = true)
                Text("Akzentfarbe", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ACCENTS.forEach { hex ->
                        val c = Color(android.graphics.Color.parseColor(hex))
                        androidx.compose.foundation.layout.Box(
                            Modifier.height(36.dp).width(36.dp).clip(RoundedCornerShape(18.dp)).background(c).clickable { accent = hex }
                                .then(if (accent.equals(hex, true)) Modifier.padding(10.dp).clip(RoundedCornerShape(8.dp)).background(Color.White) else Modifier),
                        )
                    }
                }
                Text("Standardformat", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { FORMATS.forEach { (k, l) -> FilterChip(format == k, { format = k }, label = { Text(l) }) } }
                Text("Standardton und -länge", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("sachlich" to "Sachlich", "locker" to "Locker", "jung" to "Jung").forEach { (k, l) -> FilterChip(tone == k, { tone = k }, label = { Text(l) }) }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { LENGTHS.forEach { s -> FilterChip(secs == s, { secs = s }, label = { Text(lengthLabel(s)) }) } }
                Text("Stimme im animierten Video", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("thorsten" to "Thorsten", "kerstin" to "Kerstin").forEach { (k, l) -> FilterChip(voice == k, { voice = k }, label = { Text(l) }) }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(0.9 to "Ruhig", 1.0 to "Normal", 1.1 to "Zügig").forEach { (k, l) -> FilterChip(rate == k, { rate = k }, label = { Text(l) }) }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onSave(net.jandev.parallax.data.CreatorSettings(handle.trim(), accent, format, tone, secs, voice, rate)) }) { Text("Speichern") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Abbrechen") } },
    )
}
private val VERDICT_LABEL = mapOf(
    "teilweise" to "nur teilweise belegt", "nicht_belegt" to "nicht belegt", "widerspricht" to "Quelle widerspricht", "zitat_fehlt" to "Beleg nicht gefunden",
)

/** Stand des Materials vor dem Erzeugen (wie überall in der App: Alter, Modell, seither neue Artikel). */
@Composable
private fun CreatorBasisStamp(b: net.jandev.parallax.data.CreatorBasis) {
    val at = b.analyzedAt ?: return
    when (b.kind) {
        "story", "topic" -> AnalysisStamp(
            label = if (b.kind == "story") "Story-Analyse" else "Themen-Analyse", analyzedAt = at, model = b.model,
            basis = "${b.articles} Artikel aus ${b.sources} Quellen", newCount = b.newArticles, newSources = b.newSources,
            newerHint = if (b.newerAnalysis) "Es gibt eine neuere Analyse zu diesem Thema." else null,
            extra = if (b.newArticles > 0 || b.newerAnalysis) "Tipp: Analyse erst aktualisieren, damit das Video den neuesten Stand zeigt." else null,
        )
        else -> Text("Recherche vom ${absoluteTime(at)} · ${relativeTime(at)}", style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
    }
}

/** Zusammenfassung der Belegprüfung des fertigen Skripts und der Karten. */
@Composable
private fun CheckBanner(c: net.jandev.parallax.data.CreatorCheck?) {
    c ?: return
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val checked = c.summary["checked"] ?: 0
    val problems = c.summary["problems"] ?: 0
    val (text, color) = when (c.status) {
        "pending" -> "Belegprüfung läuft … (Skript und Karten werden gegen die Quellen geprüft)" to muted
        "budget" -> "Belegprüfung übersprungen: Tagesbudget der Prüfung erreicht" to Amber2
        "off" -> "Belegprüfung ist ausgeschaltet" to muted
        "error" -> "Belegprüfung fehlgeschlagen" to Amber2
        "stale" -> "Fassung geändert – die Belegprüfung bezieht sich auf die vorige Fassung" to Amber2
        else -> if (problems == 0) "✓ Belegprüfung: alle $checked Aussagen in den Quellen gefunden" to Color(0xFF5DAE6B)
        else "⚠ Belegprüfung: $problems von $checked Aussagen nicht voll belegt – unten markiert, vor dem Posten anpassen" to Amber2
    }
    Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        if (c.status == "pending") CircularProgressIndicator(Modifier.padding(end = 8.dp).height(16.dp).width(16.dp), strokeWidth = 2.dp)
        Text(text, style = MaterialTheme.typography.bodySmall, color = color)
    }
}

private val SEG_ACTIONS = listOf("kuerzer" to "Kürzer", "einfacher" to "Einfacher", "lebendiger" to "Lebendiger", "gegenposition" to "Gegenposition")
private val HOOK_ACTIONS = listOf("einstieg" to "Anderer Einstieg", "kuerzer" to "Kürzer", "einfacher" to "Einfacher")

/** Abschnitt mit Menü zur Nachbesserung. */
@Composable
private fun RevisablePart(text: String, chk: net.jandev.parallax.data.CreatorCheckItem?, busy: Boolean, actions: List<Pair<String, String>>,
                          locked: Boolean = false, onAction: (String) -> Unit) {
    var menu by remember { mutableStateOf(false) }
    androidx.compose.foundation.layout.Box {
        Column(Modifier.clickable(enabled = !busy && !locked) { menu = true }.then(if (busy) Modifier.background(Color(0x22E0A23A)) else Modifier)) {
            CheckedText(text, chk)
        }
        androidx.compose.material3.DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            actions.forEach { (k, l) -> androidx.compose.material3.DropdownMenuItem(text = { Text(l) }, onClick = { menu = false; onAction(k) }) }
        }
    }
}

/** Alternativen (Titel, Einstieg) zum Übernehmen per Tipp. */
@Composable
private fun VariantRow(label: String, variants: List<String>, onPick: (String) -> Unit) {
    Column(Modifier.padding(vertical = 4.dp)) {
        Text("$label – tippen zum Übernehmen:", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        variants.forEach { v ->
            Text("› $v", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.fillMaxWidth().clickable { onPick(v) }.padding(vertical = 4.dp))
        }
    }
}

/** Entwurf/veröffentlicht: Veröffentlichte Videos gleicht Parallax 30 Tage lang mit neueren Analysen ab. */
@Composable
private fun PublishRow(o: CreatorOut, onStatus: (String) -> Unit) {
    val published = o.status == "published"
    Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(if (published) "Veröffentlicht" + (o.publishedAt?.let { " am ${absoluteTime(it)}" } ?: "") else "Entwurf", style = MaterialTheme.typography.bodyMedium)
            Text("Veröffentlichte Videos gleicht Parallax 30 Tage lang mit neueren Analysen ab und meldet überholte Aussagen.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(published, { onStatus(if (it) "published" else "draft") })
    }
}

/** Hinweis: neuere Analyse überholt Aussagen des Videos – mit vorbereitetem Update-Kommentar. */
@Composable
private fun OutdatedCard(fr: net.jandev.parallax.data.CreatorFreshness, copy: (String, String) -> Unit) {
    androidx.compose.material3.Card(
        Modifier.fillMaxWidth().padding(top = 8.dp),
        colors = androidx.compose.material3.CardDefaults.cardColors(containerColor = Amber2.copy(alpha = 0.14f)),
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("⚠ Teilweise überholt" + (fr.checkedAt?.let { " (Stand ${absoluteTime(it)})" } ?: ""), style = MaterialTheme.typography.titleSmall, color = Amber2)
            fr.outdated.forEach { od ->
                Text("„${od.statement}“", style = MaterialTheme.typography.bodySmall)
                Text("${od.problem} Jetzt: ${od.now}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (fr.correction.isNotBlank()) {
                Text("Update-Kommentar:", style = MaterialTheme.typography.labelMedium)
                Text(fr.correction, style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(onClick = { copy("Update-Kommentar", fr.correction) }) { Text("Kommentar kopieren") }
            }
        }
    }
}

/** Skript-Abschnitt, bei Problemen der Belegprüfung farbig markiert mit Hinweis. */
@Composable
private fun CheckedText(text: String, chk: net.jandev.parallax.data.CreatorCheckItem?) {
    val bad = chk != null && chk.verdict != "belegt"
    Column(
        if (bad) Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp)).background(Amber2.copy(alpha = 0.12f)).padding(8.dp) else Modifier,
    ) {
        Text(text, style = MaterialTheme.typography.bodyLarge)
        if (bad) Text("⚠ ${VERDICT_LABEL[chk!!.verdict] ?: chk.verdict}" + (chk.note?.let { ": $it" } ?: "") + " – Tippen: „Mit Quellen neu belegen“",
            style = MaterialTheme.typography.bodySmall, color = Amber2, modifier = Modifier.padding(top = 4.dp))
        chk?.sourceAdded?.let { Text("Quelle zugeordnet: $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

/** Kleiner Link „Als Bild teilen“: lädt eine Server-Grafik (PNG) und öffnet das Teilen-Menü. */
@Composable
fun ShareImageLink(vm: AppViewModel, path: String, subject: String, label: String = "Als Bild teilen") {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.padding(vertical = 6.dp).clickable {
            scope.launch {
                runCatching { vm.exportPdf(path) }.onSuccess { (n, b) -> shareImage(ctx, n, b, subject) }
                    .onFailure { e -> android.widget.Toast.makeText(ctx, e.message, android.widget.Toast.LENGTH_LONG).show() }
            }
        })
}

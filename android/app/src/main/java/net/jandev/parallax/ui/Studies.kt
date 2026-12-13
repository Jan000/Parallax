package net.jandev.parallax.ui

import androidx.compose.foundation.background

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AssistChip
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import net.jandev.parallax.data.StudyCard
import net.jandev.parallax.data.StudyDetail

private val TYPE_LABEL = mapOf("article" to "Zeitschriftenartikel", "preprint" to "Preprint", "review" to "Übersichtsarbeit", "book-chapter" to "Buchkapitel", "report" to "Bericht", "dissertation" to "Dissertation")
private val SOURCE_LABEL = mapOf("europepmc" to "Europe PMC", "core" to "CORE", "pdf" to "PDF", "html" to "Webseite")

/** Tab „Studien“ in der Bibliothek: alle je vom Recherche-Assistenten gefundenen Studien. */
@Composable
fun StudiesTab(vm: AppViewModel, onOpen: (Long) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    val items = remember { mutableStateListOf<StudyCard>() }
    var info by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    LaunchedEffect(query) {
        delay(300)
        loading = true
        vm.studies(query).onSuccess { p ->
            items.clear(); items.addAll(p.studies)
            info = "${p.total} Studien archiviert, davon ${p.withFulltext} mit Volltext"
            error = null
        }.onFailure { error = it.message }
        loading = false
    }
    Column(Modifier.fillMaxSize()) {
        OutlinedTextField(
            query, { query = it }, Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            placeholder = { Text("Im Archiv suchen (Titel, Abstract, Volltext)") }, singleLine = true,
        )
        info?.let { Text(it, Modifier.padding(horizontal = 16.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        error?.let { Text(it, Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error) }
        if (loading && items.isEmpty()) Box(Modifier.fillMaxWidth().padding(24.dp)) { CircularProgressIndicator() }
        else if (items.isEmpty()) Text(
            "Noch keine Studien. Der Recherche-Assistent legt jede gefundene Studie hier ab.",
            Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp)) {
            items(items, key = { it.dbId }) { st ->
                StudyRow(st) { onOpen(st.dbId) }
                HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
            }
        }
    }
}

@Composable
private fun StudyRow(st: StudyCard, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp)) {
        val head = listOfNotNull(st.year?.toString(), TYPE_LABEL[st.type] ?: st.type, st.venue).joinToString(" · ")
        Text(head, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(st.title ?: "Ohne Titel", style = MaterialTheme.typography.titleSmall, maxLines = 3, overflow = TextOverflow.Ellipsis)
        val tail = buildList {
            st.authors?.takeIf { it.isNotEmpty() }?.let { add(it.take(3).joinToString(", ")) }
            if (st.hasFulltext) add("Volltext (${SOURCE_LABEL[st.fulltextSource] ?: st.fulltextSource})") else add("nur Abstract")
        }.joinToString(" · ")
        Text(tail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
        if (st.retracted) Text("Zurückgezogen", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.error)
    }
}

/** Detailansicht einer archivierten Studie. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun StudyScreen(vm: AppViewModel, id: Long, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var st by remember { mutableStateOf<StudyDetail?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var showFull by rememberSaveable { mutableStateOf(false) }
    var fileMsg by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(id) { vm.study(id).onSuccess { st = it }.onFailure { error = it.message } }
    Scaffold(topBar = { SimpleTopBar("Studie", onBack) { AddToProjectButton(vm, "study", refId = id) } }) { pad ->
        val s = st
        if (s == null) {
            Box(Modifier.padding(pad).padding(24.dp)) { if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error) else CircularProgressIndicator() }
            return@Scaffold
        }
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            Text(listOfNotNull(s.year?.toString(), TYPE_LABEL[s.type] ?: s.type).joinToString(" · "), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(s.title ?: "Ohne Titel", style = MaterialTheme.typography.headlineSmall)
            if (s.retracted) Text("Diese Studie wurde zurückgezogen.", color = MaterialTheme.colorScheme.error, fontWeight = FontWeight.Bold)
            s.meta.warning?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Spacer(Modifier.height(8.dp))
            s.authors?.let { Text(it.joinToString(", "), style = MaterialTheme.typography.bodyMedium) }
            s.meta.institutions?.takeIf { it.isNotEmpty() }?.let { Text(it.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                val chips = buildList {
                    s.venue?.let { add(it) }
                    when (s.meta.peerReviewedVenue) { true -> add("Fachzeitschrift"); false -> if (s.type == "preprint") add("nicht begutachtet"); null -> {} }
                    s.meta.studyDesign?.takeIf { s.meta.evidence == null }?.forEach { add(it) }
                    s.meta.evidence?.designs?.forEach { add(it) }
                    s.meta.evidence?.peerReview?.let { add("Begutachtung: $it") }
                    s.meta.citedBy?.let { add("$it Zitationen") }
                    s.meta.citationPercentile?.let { add("Zitationen: Perzentil $it im Fach") }
                    s.meta.topic?.let { add(it) }
                }
                // reine Angaben – nicht antippbar, daher als Etikett statt als Chip
                chips.forEach {
                    Text(it, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                        modifier = Modifier.background(MaterialTheme.colorScheme.surfaceVariant, androidx.compose.foundation.shape.RoundedCornerShape(6.dp))
                            .padding(horizontal = 8.dp, vertical = 4.dp))
                }
            }
            s.meta.evidence?.level?.let { lv ->
                Text(
                    "Evidenzstufe $lv von 5 – ${s.meta.evidence.strength ?: ""}",
                    style = MaterialTheme.typography.labelLarge,
                    color = if (lv <= 2) androidx.compose.ui.graphics.Color(0xFF5DAE6B) else if (lv <= 3) androidx.compose.ui.graphics.Color(0xFFE0A23A) else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
            s.meta.funders?.takeIf { it.isNotEmpty() }?.let {
                Text("Gefördert von: ${it.joinToString(", ")}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp))
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                s.url?.let { u -> OutlinedButton(onClick = { openUrl(ctx, u) }) { Text("Original") } }
                if (s.hasFile) OutlinedButton(onClick = {
                    scope.launch {
                        fileMsg = "Lade Datei …"
                        runCatching { vm.exportPdf("/studies/${s.dbId}/file") }
                            .onSuccess { (name, bytes) -> fileMsg = null; if (name.endsWith(".pdf")) openPdf(ctx, name, bytes) else fileMsg = "Archiviert als ${name.substringAfterLast('.')}-Datei" }
                            .onFailure { fileMsg = it.message }
                    }
                }) { Text("Archivierte Datei") }
            }
            fileMsg?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }

            SectionTitle("Abstract")
            Text(s.abstract?.ifBlank { null } ?: "Kein Abstract verfügbar.", style = MaterialTheme.typography.bodyMedium)

            SectionTitle("Volltext")
            val ft = s.fulltext
            if (ft.isNullOrBlank()) {
                Text(s.fulltextStatus ?: "Noch nicht abgerufen. Der Assistent lädt ihn, wenn er die Studie genauer liest.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else {
                Text(
                    "Quelle: ${SOURCE_LABEL[s.fulltextSource] ?: s.fulltextSource} · ${"%,d".format(ft.length).replace(',', '.')} Zeichen",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                val shown = if (showFull || ft.length <= 4000) ft else ft.take(4000) + " …"
                Text(shown, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 6.dp))
                if (ft.length > 4000) TextButton(onClick = { showFull = !showFull }) { Text(if (showFull) "Weniger anzeigen" else "Ganzen Volltext anzeigen") }
            }
            Spacer(Modifier.height(12.dp))
            Text(
                "Archiviert seit ${s.firstSeenAt?.let { absoluteTime(it) } ?: "–"} · vom Assistenten ${s.useCount}× gelesen",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun SectionTitle(t: String) {
    Text(t.uppercase(), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 20.dp, bottom = 6.dp))
}

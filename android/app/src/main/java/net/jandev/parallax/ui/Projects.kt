package net.jandev.parallax.ui

import android.content.ClipData
import android.content.Intent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import net.jandev.parallax.data.ProjectDetail
import net.jandev.parallax.data.ProjectItemOut
import net.jandev.parallax.data.ProjectSummary

val FolderAddIcon: ImageVector = ImageVector.Builder("FolderAdd", 24.dp, 24.dp, 24f, 24f).addPath(
    addPathNodes("M20,6h-8l-2,-2L4,4c-1.11,0 -1.99,0.89 -1.99,2L2,18c0,1.11 0.89,2 2,2h16c1.11,0 2,-0.89 2,-2L22,8c0,-1.11 -0.89,-2 -2,-2zM19,14h-3v3h-2v-3h-3v-2h3L14,9h2v3h3v2z"),
    fill = SolidColor(Color.Black),
).build()

private val KIND_LABEL = mapOf(
    "story" to "Story", "topic" to "Themen-Analyse", "dossier" to "Dossier", "chat" to "Gespräch", "study" to "Studie",
    "article" to "Artikel", "actor" to "Akteur", "url" to "Link", "note" to "Notiz",
)
private val STYLES = listOf("apa" to "APA", "harvard" to "Harvard", "din" to "DIN ISO 690", "bibtex" to "BibTeX", "ris" to "RIS (Zotero)")

/** Navigationsziele für Projekteinträge. */
class ProjectNav(
    val story: (Long) -> Unit, val topic: (Long) -> Unit, val dossier: (Long) -> Unit, val chat: (Long) -> Unit,
    val study: (Long) -> Unit, val actor: (String) -> Unit, val creator: (Long) -> Unit = {},
)

/** Tab „Projekte“ in der Bibliothek. */
@Composable
fun ProjectsTab(vm: AppViewModel, onOpen: (Long) -> Unit) {
    var list by remember { mutableStateOf<List<ProjectSummary>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var creating by remember { mutableStateOf(false) }
    var reload by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) { vm.projects().onSuccess { list = it }.onFailure { error = it.message } }
    Box(Modifier.fillMaxSize()) {
        when {
            error != null -> Text(error!!, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
            list == null -> CircularProgressIndicator(Modifier.align(Alignment.Center))
            list!!.isEmpty() -> Text(
                "Projekte bündeln alles zu einem Thema: Storys, Analysen, Gespräche, Studien, Akteure, Links und eigene Notizen – " +
                    "mit Quellenverzeichnis (APA, Harvard, DIN, BibTeX, RIS). Hinzufügen über das Ordner-Symbol in Story, Analyse, Studie, Akteur oder Chat.",
                Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            else -> LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 96.dp)) {
                items(list!!, key = { it.id }) { p ->
                    Column(Modifier.fillMaxWidth().clickable { onOpen(p.id) }.padding(horizontal = 16.dp, vertical = 12.dp)) {
                        Text(p.name, style = MaterialTheme.typography.titleSmall)
                        Text("${p.items} Einträge" + (p.updatedAt?.let { " · " + relativeTime(it) } ?: ""), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                }
            }
        }
        ExtendedFloatingActionButton(onClick = { creating = true }, icon = { Icon(Icons.Filled.Add, null) }, text = { Text("Neues Projekt") },
            modifier = Modifier.align(Alignment.BottomEnd).padding(16.dp))
    }
    if (creating) NameDialog("Neues Projekt", onDismiss = { creating = false }) { name ->
        scope.launch { vm.createProject(name).onSuccess { creating = false; onOpen(it.id) } }
    }
}

@Composable
private fun NameDialog(title: String, onDismiss: () -> Unit, onOk: (String) -> Unit) {
    var name by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss, title = { Text(title) },
        text = { OutlinedTextField(name, { name = it }, label = { Text("Name, z. B. Hausarbeit Mindestlohn") }, singleLine = true) },
        confirmButton = { TextButton(onClick = { onOk(name.trim()) }, enabled = name.isNotBlank()) { Text("Anlegen") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Abbrechen") } },
    )
}

/** Dialog „Zu Projekt hinzufügen“ – bestehendes Projekt wählen oder neues anlegen. */
@Composable
fun AddToProjectDialog(vm: AppViewModel, kind: String, refId: Long? = null, refText: String? = null, title: String? = null, onDone: (String?) -> Unit) {
    var list by remember { mutableStateOf<List<ProjectSummary>?>(null) }
    var newName by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { vm.projects().onSuccess { list = it } }
    fun add(pid: Long, pname: String) = scope.launch {
        vm.addToProject(pid, kind, refId, refText, title, note.trim().ifBlank { null })
            .onSuccess { onDone("Zu „$pname“ hinzugefügt") }.onFailure { onDone(it.message) }
    }
    AlertDialog(
        onDismissRequest = { onDone(null) },
        title = { Text("Zu Projekt hinzufügen") },
        text = {
            Column(Modifier.heightIn(max = 460.dp).verticalScroll(rememberScrollState())) {
                OutlinedTextField(note, { note = it }, Modifier.fillMaxWidth(), label = { Text("Notiz (optional)") }, minLines = 2)
                list?.forEach { p ->
                    Text(p.name, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.fillMaxWidth().clickable { add(p.id, p.name) }.padding(vertical = 10.dp))
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(newName, { newName = it }, Modifier.weight(1f).padding(top = 8.dp), label = { Text("Neues Projekt") }, singleLine = true)
                    TextButton(onClick = {
                        scope.launch { vm.createProject(newName.trim()).onSuccess { add(it.id, it.name) } }
                    }, enabled = newName.isNotBlank()) { Text("Anlegen") }
                }
            }
        },
        confirmButton = { TextButton(onClick = { onDone(null) }) { Text("Abbrechen") } },
    )
}

/** Ordner-Symbol für Kopfzeilen: öffnet den Dialog und meldet das Ergebnis als Toast. */
@Composable
fun AddToProjectButton(vm: AppViewModel, kind: String, refId: Long? = null, refText: String? = null, title: String? = null) {
    var open by remember { mutableStateOf(false) }
    val ctx = LocalContext.current
    IconButton(onClick = { open = true }) { Icon(FolderAddIcon, "Zu Projekt hinzufügen") }
    if (open) AddToProjectDialog(vm, kind, refId, refText, title) { msg ->
        open = false
        msg?.let { android.widget.Toast.makeText(ctx, it, android.widget.Toast.LENGTH_SHORT).show() }
    }
}

/** Projektansicht: Einträge nach Art, Notizen, Quellenverzeichnis. */
@Composable
fun ProjectScreen(vm: AppViewModel, id: Long, nav: ProjectNav, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val clipboard = LocalClipboard.current
    val scope = rememberCoroutineScope()
    var p by remember { mutableStateOf<ProjectDetail?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    var noteEdit by remember { mutableStateOf<ProjectItemOut?>(null) }
    var newNote by remember { mutableStateOf(false) }
    var newLink by remember { mutableStateOf(false) }
    var style by remember { mutableStateOf("apa") }
    var bib by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    LaunchedEffect(id, reload) { vm.project(id).onSuccess { p = it } }
    LaunchedEffect(id, reload, style) { bib = null; vm.bibliography(id, style).onSuccess { bib = it }.onFailure { bib = it.message } }

    fun open(it: ProjectItemOut) {
        val rid = it.refId
        when (it.kind) {
            "story" -> rid?.let(nav.story); "topic" -> rid?.let(nav.topic); "dossier" -> rid?.let(nav.dossier)
            "chat" -> rid?.let(nav.chat); "study" -> rid?.let(nav.study); "actor" -> it.refText?.let(nav.actor)
            "url" -> it.refText?.let { u -> openUrl(ctx, u) }; "note" -> noteEdit = it
        }
    }
    Scaffold(topBar = {
        SimpleTopBar(p?.name ?: "Projekt", onBack) { IconButton(onClick = { confirmDelete = true }) { Icon(Icons.Filled.Delete, "Projekt löschen") } }
    }) { pad ->
        val d = p
        if (d == null) { Box(Modifier.padding(pad).fillMaxSize()) { CircularProgressIndicator(Modifier.align(Alignment.Center)) }; return@Scaffold }
        LazyColumn(Modifier.padding(pad).fillMaxSize(), contentPadding = PaddingValues(16.dp)) {
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { newNote = true }) { Text("Notiz") }
                    OutlinedButton(onClick = { newLink = true }) { Text("Link") }
                    OutlinedButton(onClick = { nav.creator(id) }, enabled = d.items.isNotEmpty()) { Text("Video") }
                }
                if (d.items.isEmpty()) Text("Noch leer. Füge Material über das Ordner-Symbol in Story, Analyse, Studie, Akteur oder Chat hinzu.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 8.dp))
            }
            items(d.items, key = { it.id }) { it ->
                Row(Modifier.fillMaxWidth().clickable { open(it) }.padding(vertical = 10.dp), verticalAlignment = Alignment.Top) {
                    Column(Modifier.weight(1f)) {
                        Text(KIND_LABEL[it.kind] ?: it.kind, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(it.title ?: "", style = MaterialTheme.typography.bodyMedium, maxLines = 3, overflow = TextOverflow.Ellipsis)
                        it.note?.takeIf { n -> n.isNotBlank() && it.kind != "note" || (it.kind == "note" && n != it.title) }?.let { n ->
                            Text(n, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 4, overflow = TextOverflow.Ellipsis)
                        }
                    }
                    IconButton(onClick = { scope.launch { vm.deleteProjectItem(id, it.id); reload++ } }) { Icon(Icons.Filled.Delete, "Entfernen", tint = MaterialTheme.colorScheme.onSurfaceVariant) }
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            }
            item {
                Text("QUELLENVERZEICHNIS", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 20.dp, bottom = 6.dp))
                androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    STYLES.forEach { (k, l) -> FilterChip(style == k, { style = k }, label = { Text(l) }) }
                }
                Text("Artikel, auf die sich die Analysen stützen, Studien und Links – eigene KI-Analysen sind keine zitierfähigen Quellen.",
                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                val b = bib
                if (b == null) CircularProgressIndicator(Modifier.padding(12.dp)) else {
                    val code = style in setOf("bibtex", "ris")
                    val plain = if (code) b else b.replace("*", "")
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 6.dp)) {
                        OutlinedButton(onClick = {
                            // HTML mit Kursivschrift: beim Einfügen in Word/Google Docs bleibt die Formatierung erhalten
                            val clip = if (code) ClipData.newPlainText("Quellen", b) else ClipData.newHtmlText("Quellen", plain, bibHtml(b))
                            scope.launch { clipboard.setClipEntry(androidx.compose.ui.platform.ClipEntry(clip)) }
                        }) { Text("Kopieren") }
                        OutlinedButton(onClick = {
                            ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, "Quellen: ${d.name}").putExtra(Intent.EXTRA_TEXT, plain), "Quellenverzeichnis teilen"))
                        }) { Text("Teilen") }
                    }
                    SelectionContainer {
                        if (code) Text(b, style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace)
                        else Column { b.lines().filter { it.isNotBlank() }.forEach { Text(italicStars(it), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 10.dp)) } }
                    }
                }
            }
        }
    }
    if (newNote || noteEdit != null) {
        var txt by remember(noteEdit) { mutableStateOf(noteEdit?.note ?: "") }
        AlertDialog(
            onDismissRequest = { newNote = false; noteEdit = null }, title = { Text(if (noteEdit != null) "Notiz bearbeiten" else "Neue Notiz") },
            text = { OutlinedTextField(txt, { txt = it }, Modifier.fillMaxWidth(), minLines = 5) },
            confirmButton = {
                TextButton(onClick = {
                    scope.launch {
                        val e = noteEdit
                        if (e != null) vm.updateProjectNote(id, e.id, txt) else vm.addToProject(id, "note", note = txt)
                        newNote = false; noteEdit = null; reload++
                    }
                }, enabled = txt.isNotBlank()) { Text("Speichern") }
            },
            dismissButton = { TextButton(onClick = { newNote = false; noteEdit = null }) { Text("Abbrechen") } },
        )
    }
    if (newLink) {
        var url by remember { mutableStateOf("") }
        var t by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { newLink = false }, title = { Text("Link hinzufügen") },
            text = {
                Column {
                    OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth(), label = { Text("URL") }, singleLine = true)
                    OutlinedTextField(t, { t = it }, Modifier.fillMaxWidth().padding(top = 6.dp), label = { Text("Titel") }, singleLine = true)
                }
            },
            confirmButton = {
                TextButton(onClick = { scope.launch { vm.addToProject(id, "url", refText = url.trim(), title = t.trim().ifBlank { null }); newLink = false; reload++ } },
                    enabled = url.startsWith("http")) { Text("Hinzufügen") }
            },
            dismissButton = { TextButton(onClick = { newLink = false }) { Text("Abbrechen") } },
        )
    }
    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false }, title = { Text("Projekt löschen?") },
        text = { Text("Die Einträge werden aus dem Projekt entfernt; Storys, Analysen, Gespräche und Studien selbst bleiben erhalten.") },
        confirmButton = { TextButton(onClick = { scope.launch { vm.deleteProject(id); confirmDelete = false; onBack() } }) { Text("Löschen") } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Abbrechen") } },
    )
}


/** „*Titel*“ (Markdown-Kursiv aus dem Server-Verzeichnis) als kursiven Text darstellen. */
private fun italicStars(s: String) = androidx.compose.ui.text.buildAnnotatedString {
    s.split("*").forEachIndexed { i, part ->
        if (i % 2 == 1) withStyle(androidx.compose.ui.text.SpanStyle(fontStyle = androidx.compose.ui.text.font.FontStyle.Italic)) { append(part) } else append(part)
    }
}

private fun bibHtml(s: String): String = s.lines().filter { it.isNotBlank() }.joinToString("") { line ->
    val esc = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    "<p>" + esc.split("*").mapIndexed { i, p -> if (i % 2 == 1) "<i>$p</i>" else p }.joinToString("") + "</p>"
}

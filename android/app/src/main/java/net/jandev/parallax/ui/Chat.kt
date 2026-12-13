package net.jandev.parallax.ui

import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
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
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.CHAT_DEPTHS
import net.jandev.parallax.data.ChatAction
import net.jandev.parallax.data.ChatAttachment
import net.jandev.parallax.data.ChatItem
import net.jandev.parallax.data.ChatSettings
import net.jandev.parallax.data.ChatSettingsUpdate
import net.jandev.parallax.data.ChatToolChip
import net.jandev.parallax.data.ChatVerification

val ChatIcon = androidx.compose.ui.graphics.vector.ImageVector.Builder("Chat", 24.dp, 24.dp, 24f, 24f)
    .addPath(
        androidx.compose.ui.graphics.vector.addPathNodes(
            "M20,2H4C2.9,2 2,2.9 2,4v18l4,-4h14c1.1,0 2,-0.9 2,-2V4C22,2.9 21.1,2 20,2zM6,9h12v2H6V9zM14,14H6v-2h8V14zM18,8H6V6h12V8z",
        ),
        fill = androidx.compose.ui.graphics.SolidColor(androidx.compose.ui.graphics.Color.Black),
    ).build()

// ---------------------------------------------------------------- Gesprächsliste

@Composable
fun ChatListScreen(vm: AppViewModel, onBack: () -> Unit, onOpen: (Long) -> Unit, onNew: () -> Unit, onSettings: () -> Unit, onClaim: () -> Unit = {}) {
    val state by vm.chats.collectAsStateWithLifecycle()
    var confirmDelete by remember { mutableStateOf<Long?>(null) }
    LaunchedEffect(Unit) { vm.loadChats() }
    Scaffold(
        topBar = { SimpleTopBar("Recherche", onBack) { IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, "Einstellungen") } } },
        floatingActionButton = {
            Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                ExtendedFloatingActionButton(
                    onClick = onClaim, icon = { Icon(Icons.Filled.Check, null) }, text = { Text("Behauptung prüfen") },
                    containerColor = MaterialTheme.colorScheme.secondaryContainer,
                )
                ExtendedFloatingActionButton(onClick = onNew, icon = { Icon(Icons.Filled.Add, null) }, text = { Text("Neue Frage") })
            }
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> if (s.value.isEmpty()) {
                    Text(
                        "Der Recherche-Assistent durchsucht Storys, Artikel, Transkripte, Analysen und Dossiers und antwortet mit Quellen. " +
                            "Kostenpflichtige Schritte (z. B. neue Analysen) schlägt er nur vor – du bestätigst sie mit Kostenangebot.",
                        Modifier.padding(24.dp), color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                } else LazyColumn(Modifier.fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 168.dp)) {
                    // Unten Platz für die beiden Knöpfe lassen, damit die letzten Gespräche erreichbar bleiben
                    items(s.value, key = { it.id }) { c ->
                        Row(Modifier.fillMaxWidth().clickable { onOpen(c.id) }.padding(horizontal = 16.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(c.title ?: "Neues Gespräch", style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Text(
                                    relativeTime(c.updatedAt) + " · " + modelName(c.model) + " · " + euro(c.costEur, 3) +
                                        (if (c.status == "waiting") " · wartet auf Bestätigung" else ""),
                                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            IconButton(onClick = { confirmDelete = c.id }) {
                                Icon(Icons.Filled.Delete, "Löschen", tint = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.5f), modifier = Modifier.size(20.dp))
                            }
                        }
                        HorizontalDivider(Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.outlineVariant)
                    }
                }
            }
        }
    }
    confirmDelete?.let { id ->
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("Gespräch löschen?") },
            confirmButton = { TextButton(onClick = { vm.deleteChat(id); confirmDelete = null }) { Text("Löschen") } },
            dismissButton = { TextButton(onClick = { confirmDelete = null }) { Text("Abbrechen") } },
        )
    }
}

// ---------------------------------------------------------------- Gespräch

/** Ein Gesprächsschritt: Frage + Antwortteile (je LLM-Runde einer, in zeitlicher Reihenfolge) bis zur nächsten Frage. */
private data class Turn(val user: String?, val parts: List<ChatItem>) {
    val cost get() = parts.sumOf { it.costEur }
    val text get() = parts.map { it.text }.filter { it.isNotBlank() }.joinToString("\n\n")
}

private fun turns(items: List<ChatItem>): List<Turn> {
    val out = mutableListOf<Turn>()
    var cur: Turn? = null
    for (it in items) {
        if (it.role == "user") {
            cur?.let(out::add)
            cur = Turn(it.text, emptyList())
        } else {
            val c = cur ?: Turn(null, emptyList())
            cur = c.copy(parts = c.parts + it)
        }
    }
    cur?.let(out::add)
    return out
}

@Composable
fun ChatScreen(vm: AppViewModel, onBack: () -> Unit, onInternalLink: (kind: String, id: Long) -> Unit, onActor: (String) -> Unit = {}, onCreator: (Long) -> Unit = {}) {
    val st by vm.chat.collectAsStateWithLifecycle()
    val ctx = LocalContext.current
    var input by rememberSaveable { mutableStateOf("") }
    val list = rememberLazyListState()
    val d = st.detail
    val all = remember(d?.items) { turns(d?.items.orEmpty()) }
    val chatCfg by vm.chatSettings.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { if (chatCfg !is Load.Ok) vm.loadChatSettings() }
    val depth = st.depth.ifEmpty { d?.depth.orEmpty() }.ifEmpty { (chatCfg as? Load.Ok)?.value?.depth ?: "gruendlich" }
    val onLink: (String) -> Unit = { url ->
        val m = Regex("^parallax://(story|topic|dossier|group)/(\\d+)").find(url)
        when {
            m != null -> onInternalLink(m.groupValues[1], m.groupValues[2].toLong())
            url.startsWith("parallax://actor/") -> onActor(android.net.Uri.decode(url.removePrefix("parallax://actor/")))
            else -> openUrl(ctx, url)
        }
    }
    val count = all.size + (if (st.live != null) 1 else 0)
    LaunchedEffect(count, st.live?.text?.length, st.live?.actions?.size) { if (count > 0) list.animateScrollToItem(count - 1, scrollOffset = Int.MAX_VALUE / 2) }

    Scaffold(topBar = {
        SimpleTopBar(d?.title ?: st.context["title"]?.let { "Fragen: $it" } ?: "Neue Frage", onBack) {
            if (d != null && d.items.isNotEmpty()) AddToProjectButton(vm, "chat", refId = d.id)
            if (d != null && d.items.isNotEmpty()) ShareMenu(d.title ?: "Recherche", pdf = { vm.chatPdf("/chat/sessions/${d.id}/export.pdf") }, onCreator = { onCreator(d.id) }) { _ ->
                all.joinToString("\n\n") { t -> listOfNotNull(t.user?.let { "Frage: $it" }, t.text.ifBlank { null }).joinToString("\n\n") }
            }
        }
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().imePadding()) {
            Box(Modifier.weight(1f).fillMaxWidth()) {
                if (st.loading) CircularProgressIndicator(Modifier.align(Alignment.Center))
                else if (count == 0) {
                    Column(Modifier.padding(24.dp)) {
                        Text(
                            if (st.context.isNotEmpty()) "Frag etwas zu „${st.context["title"]}“ – der Assistent kennt den Bezug."
                            else "Frag nach Storys, Hintergründen, Unterschieden zwischen den Bubbles oder lass Dossiers und Analysen auswerten.",
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        val examples = if (st.context.isNotEmpty()) listOf("Worin unterscheiden sich die Darstellungen?", "Was ist seit der letzten Analyse passiert?", "Welche Fakten sind unstrittig?")
                        else listOf("Was sind heute die wichtigsten Storys?", "Worüber berichten nur einzelne Bubbles?", "Fasse meine Dossiers zusammen")
                        FlowRow(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            examples.forEach { e -> AssistChip(onClick = { vm.sendChat(e) }, label = { Text(e) }) }
                        }
                    }
                } else LazyColumn(Modifier.fillMaxSize(), state = list, contentPadding = androidx.compose.foundation.layout.PaddingValues(12.dp)) {
                    items(all.size) { i ->
                        val t = all[i]
                        TurnView(t.user, t.parts.map { p -> Part(p.text, p.tools.map { it.label to it.status }, p.actions, p.attachments, p.verification, p.id) }, t.cost, false, st.busy, vm, onLink)
                    }
                    st.live?.let { l ->
                        item {
                            TurnView(l.userText, listOf(Part(l.text, l.tools.map { it.label to it.status }, l.actions, l.attachments)), null, l.thinking, true, vm, onLink)
                        }
                    }
                    st.error?.let { e -> item {
                        Column(Modifier.padding(8.dp)) {
                            Text(e, color = MaterialTheme.colorScheme.error)
                            if (st.budgetBlocked && !st.busy) OverBudgetButton(
                                "Trotzdem fortfahren",
                                "Das Tagesbudget des Assistenten ist erreicht. Diese Antwort trotzdem fortsetzen? Die Kosten werden normal verbucht, das Guthaben wird weiterhin geprüft.",
                            ) { vm.continueChatOverBudget() }
                        }
                    } }
                }
            }
            if (count == 0) st.error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 16.dp)) }
            DepthChips(depth, Modifier.padding(start = 12.dp, end = 12.dp, top = 4.dp)) { vm.setChatDepth(it) }
            Row(Modifier.fillMaxWidth().padding(start = 8.dp, end = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    input, { input = it }, Modifier.weight(1f),
                    placeholder = { Text("Frage stellen …") }, maxLines = 5,
                )
                if (st.busy) IconButton(onClick = { vm.stopChatStream() }) { Icon(Icons.Filled.Close, "Anzeige stoppen") }
                else IconButton(onClick = { vm.sendChat(input); input = "" }, enabled = input.isNotBlank()) { Icon(Icons.AutoMirrored.Filled.Send, "Senden") }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TurnView(user: String?, parts: List<Part>, cost: Double?, thinking: Boolean, busy: Boolean, vm: AppViewModel, onLink: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(bottom = 12.dp)) {
        user?.let {
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
                Text(
                    it, Modifier.widthIn(max = 320.dp).background(MaterialTheme.colorScheme.primaryContainer, RoundedCornerShape(14.dp)).padding(10.dp),
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                )
            }
            Spacer(Modifier.size(8.dp))
        }
        parts.forEach { PartView(it, busy, vm, onLink) }
        if (thinking) Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
            Text("  denkt nach …", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (cost != null && cost > 0) Text(euro(cost, 4), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 2.dp))
            val all = parts.map { it.text }.filter { it.isNotBlank() }.joinToString("\n\n")
            if (cost != null && all.isNotBlank()) TextButton(onClick = { vm.listenText(user ?: "Antwort", all) }) { Text("Vorlesen", style = MaterialTheme.typography.labelMedium) }
        }
    }
}

private data class Part(
    val text: String, val tools: List<Pair<String, String>>, val actions: List<ChatAction>, val attachments: List<ChatAttachment>,
    val verification: ChatVerification? = null,
    val messageId: Long? = null,
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PartView(p: Part, busy: Boolean, vm: AppViewModel, onLink: (String) -> Unit) {
    val (text, tools, actions, attachments, verification) = p
    Column(Modifier.fillMaxWidth()) {
        if (tools.isNotEmpty()) FlowRow(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            tools.forEach { (label, status) ->
                val mark = when (status) { "done" -> "✓ "; "failed" -> "✗ "; "declined" -> "– "; else -> "… " }
                Text(
                    mark + label, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.widthIn(max = 300.dp).background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(8.dp)).padding(horizontal = 6.dp, vertical = 2.dp),
                )
            }
        }
        if (text.isNotBlank()) SelectionContainer { MarkdownText(text, onLink, Modifier.padding(top = 4.dp)) }
        actions.forEach { ActionCard(it, busy, vm) }
        attachments.forEach { AttachmentChip(it, vm) }
        verification?.let { v ->
            if (v.status == "budget") {
                Text("Belegprüfung übersprungen: Tagesbudget der Prüfung erreicht.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 8.dp))
                p.messageId?.let { mid -> OverBudgetButton("Trotz Budget prüfen (< 1 Cent)",
                    "Das Tagesbudget der Belegprüfung ist erreicht. Diese Antwort trotzdem prüfen? Die Kosten werden normal verbucht.",
                    enabled = !busy) { vm.verifyChatMessage(mid) } }
            } else ClaimCheck(v)
        }
    }
}

/** Ergebnis der Belegprüfung: Stützt das gelesene Material die Teilaussagen der Prüfung? */
@Composable
private fun ClaimCheck(v: ChatVerification) {
    if (v.status != "ok" || v.checked == 0) return
    var open by rememberSaveable { mutableStateOf(false) }
    val all = v.problems.isEmpty()
    Card(
        Modifier.fillMaxWidth().padding(top = 8.dp).clickable(enabled = !all) { open = !open },
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f)),
    ) {
        Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
            Text(
                (if (all) "✓ " else "") + "Belegprüfung: ${v.belegt} von ${v.checked} Teilaussagen durch das gelesene Material belegt" +
                    (if (!all) (if (open) " ▴" else " ▾") else ""),
                style = MaterialTheme.typography.labelMedium,
                color = if (all) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (open) v.problems.forEach { p ->
                val label = when (p.verdict) {
                    "teilweise" -> "teilweise belegt"; "nicht_belegt" -> "nicht im Material"; "widerspricht" -> "Material widerspricht"
                    "zitat_fehlt" -> "Beleg nicht auffindbar"; else -> p.verdict ?: ""
                }
                Text("• " + (if (p.statement.length > 160) p.statement.take(157).trimEnd() + " …" else p.statement), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 6.dp))
                Text("$label${p.note?.let { " – $it" } ?: ""}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun ActionCard(a: ChatAction, busy: Boolean, vm: AppViewModel) {
    val q = a.quote
    var model by rememberSaveable(a.id) { mutableStateOf(q?.defaultModel ?: "") }
    Card(Modifier.fillMaxWidth().padding(top = 8.dp), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)) {
        Column(Modifier.padding(12.dp)) {
            Text(a.summary, style = MaterialTheme.typography.titleSmall)
            when (a.status) {
                "pending" -> {
                    if (q != null && q.quotes.isNotEmpty()) {
                        q.articles?.let { Text("$it Artikel als Grundlage", style = MaterialTheme.typography.bodySmall) }
                        ModelQuotePicker(q.quotes, model, q.defaultModel) { model = it }
                    }
                    val sel = q?.quotes?.firstOrNull { it.model == model }
                    Column(Modifier.fillMaxWidth().padding(top = 8.dp)) {
                        Button(
                            onClick = { vm.decideChat(a.id, true, if (sel != null) model else "", sel?.withinBudget == false) },
                            enabled = !busy && (sel == null || sel.creditOk),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                when {
                                    sel == null -> "Bestätigen"
                                    !sel.creditOk -> "Guthaben reicht nicht"
                                    !sel.withinBudget -> "Trotz Budget ausführen (≈ ${euro(sel.expectedEur, 3)})"
                                    else -> "Mit ${modelName(sel.model).removePrefix("Claude ")} ausführen (≈ ${euro(sel.expectedEur, 3)})"
                                },
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                            )
                        }
                        OutlinedButton(onClick = { vm.decideChat(a.id, false, "", false) }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("Ablehnen") }
                    }
                }
                else -> Text(
                    when (a.status) { "confirmed" -> "Läuft …"; "done" -> "Erledigt"; "declined" -> "Abgelehnt"; "failed" -> "Fehlgeschlagen"; else -> a.status },
                    style = MaterialTheme.typography.bodySmall,
                    color = if (a.status == "failed") MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun AttachmentChip(att: ChatAttachment, vm: AppViewModel) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(top = 6.dp)) {
        fun load(action: (String, ByteArray) -> Unit) {
            Toast.makeText(ctx, "PDF wird geladen …", Toast.LENGTH_SHORT).show()
            scope.launch { runCatching { vm.chatPdf(att.path) }.onSuccess { (n, b) -> action(n, b) }.onFailure { Toast.makeText(ctx, "PDF fehlgeschlagen: ${it.message}", Toast.LENGTH_LONG).show() } }
        }
        AssistChip(onClick = { load { n, b -> openPdf(ctx, n, b) } }, label = { Text("📄 ${att.title} öffnen") })
        AssistChip(onClick = { load { n, b -> sharePdf(ctx, n, b, att.title, whatsapp = false) } }, label = { Text("Teilen") })
    }
}

// ---------------------------------------------------------------- Markdown (schlank)

/** Überschriften, Listen, **fett**, *kursiv*, `code`, [Links](url) – mehr liefert der Assistent nicht. */
@Composable
fun MarkdownText(text: String, onLink: (String) -> Unit, modifier: Modifier = Modifier) {
    val linkColor = MaterialTheme.colorScheme.primary
    val styles = TextLinkStyles(SpanStyle(color = linkColor, textDecoration = TextDecoration.Underline))
    Column(modifier) {
        val lines = text.trimEnd().lines()
        var i = 0
        while (i < lines.size) {
            val raw = lines[i]
            val line = raw.trimEnd()
            when {
                line.isBlank() -> Spacer(Modifier.size(6.dp))
                line.startsWith("#") -> {
                    val level = line.takeWhile { it == '#' }.length
                    Text(
                        inline(line.drop(level).trim(), styles, onLink),
                        style = if (level <= 2) MaterialTheme.typography.titleMedium else MaterialTheme.typography.titleSmall,
                        modifier = Modifier.padding(top = 6.dp, bottom = 2.dp),
                    )
                }
                Regex("^\\s*([-*•]|\\d+[.)])\\s+").containsMatchIn(line) -> {
                    val m = Regex("^(\\s*)([-*•]|\\d+[.)])\\s+").find(line)!!
                    val indent = (m.groupValues[1].length / 2).coerceAtMost(3)
                    val bullet = if (m.groupValues[2].first().isDigit()) m.groupValues[2] else "•"
                    Row(Modifier.padding(start = (indent * 14).dp, top = 1.dp)) {
                        Text(bullet, Modifier.widthIn(min = 18.dp), style = MaterialTheme.typography.bodyMedium)
                        Text(inline(line.substring(m.value.length), styles, onLink), style = MaterialTheme.typography.bodyMedium)
                    }
                }
                line.trim() == "---" -> HorizontalDivider(Modifier.padding(vertical = 6.dp))
                line.trimStart().startsWith("|") -> {
                    // Markdown-Tabelle: alle zusammenhängenden |-Zeilen
                    val rows = mutableListOf(line)
                    while (i + 1 < lines.size && lines[i + 1].trimStart().startsWith("|")) { i++; rows.add(lines[i].trimEnd()) }
                    MarkdownTable(rows, styles, onLink)
                }
                else -> {
                    // Absatz: Folgezeilen ohne Leerzeile zusammenfassen
                    val sb = StringBuilder(line)
                    while (i + 1 < lines.size && lines[i + 1].isNotBlank() && !lines[i + 1].trimStart().let { n ->
                            n.startsWith("#") || n.startsWith("|") || Regex("^([-*•]|\\d+[.)])\\s+").containsMatchIn(n) || n == "---"
                        }) { i++; sb.append('\n').append(lines[i].trimEnd()) }
                    Text(inline(sb.toString(), styles, onLink), style = MaterialTheme.typography.bodyMedium)
                }
            }
            i++
        }
    }
}

private val TABLE_SEP = Regex("""^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$""")
private val NUMERIC = Regex("""^[-+−]?[\d.,]+\s*(%|€|\$|ct|kWh|Mio\.?|Mrd\.?)?$""")

/** Markdown-Tabelle: Kopfzeile fett, Spaltenbreite nach Inhalt, Zahlen rechtsbündig, bei Bedarf seitlich scrollbar. */
@Composable
private fun MarkdownTable(rows: List<String>, styles: TextLinkStyles, onLink: (String) -> Unit) {
    fun cells(r: String) = r.trim().removePrefix("|").removeSuffix("|").split("|").map { it.trim() }
    val body = rows.filterNot { TABLE_SEP.matches(it.trim()) }.map(::cells)
    if (body.isEmpty()) return
    val header = if (rows.size > 1 && TABLE_SEP.matches(rows[1].trim())) body.first() else null
    val data = if (header != null) body.drop(1) else body
    val cols = body.maxOf { it.size }
    val plain = { s: String -> s.replace(Regex("""\[([^\]]+)]\([^)]*\)"""), "$1").replace("**", "") }
    val widths = (0 until cols).map { c -> (body.maxOf { plain(it.getOrElse(c) { "" }).length } * 8 + 20).coerceIn(56, 240).dp }
    val line = MaterialTheme.colorScheme.outlineVariant
    Box(Modifier.padding(vertical = 6.dp).horizontalScroll(rememberScrollState())) {
        Column {
            listOfNotNull(header).plus(data).forEachIndexed { ri, r ->
                val isHead = header != null && ri == 0
                Row(Modifier.background(if (isHead) MaterialTheme.colorScheme.surfaceVariant else androidx.compose.ui.graphics.Color.Transparent)) {
                    (0 until cols).forEach { c ->
                        val v = r.getOrElse(c) { "" }
                        val num = !isHead && NUMERIC.matches(plain(v))
                        Text(
                            inline(v, styles, onLink),
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = if (isHead) FontWeight.SemiBold else null,
                            textAlign = if (num) androidx.compose.ui.text.style.TextAlign.End else androidx.compose.ui.text.style.TextAlign.Start,
                            modifier = Modifier.width(widths[c]).padding(horizontal = 6.dp, vertical = 5.dp),
                        )
                    }
                }
                HorizontalDivider(Modifier.width(widths.fold(0.dp) { a, b -> a + b }), color = line)
            }
        }
    }
}

private val INLINE = Regex("\\*\\*(.+?)\\*\\*|\\[([^\\]]+)]\\(([^)\\s]+)\\)|`([^`]+)`|(?<![*\\w])\\*(?!\\s)(.+?)(?<!\\s)\\*(?!\\*)")

private fun inline(s: String, styles: TextLinkStyles, onLink: (String) -> Unit): AnnotatedString = buildAnnotatedString {
    var pos = 0
    for (m in INLINE.findAll(s)) {
        append(s.substring(pos, m.range.first))
        val g = m.groupValues
        when {
            g[1].isNotEmpty() -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(inline(g[1], styles, onLink)) }
            g[2].isNotEmpty() -> {
                val url = g[3]
                withLink(LinkAnnotation.Clickable(url, styles) { onLink(url) }) { append(g[2]) }
            }
            g[4].isNotEmpty() -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace)) { append(g[4]) }
            g[5].isNotEmpty() -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(g[5]) }
        }
        pos = m.range.last + 1
    }
    append(s.substring(pos))
}

// ---------------------------------------------------------------- Einstellungen

@Composable
fun ChatSettingsScreen(vm: AppViewModel, onBack: () -> Unit) {
    val state by vm.chatSettings.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadChatSettings() }
    Scaffold(topBar = { SimpleTopBar("Recherche-Assistent", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = state) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> ChatSettingsForm(vm, s.value)
            }
        }
    }
}

/** Recherchetiefe wählen: Schnell (ohne Nachrecherche), Gründlich (Belege selbst lesen, eine kritische Durchsicht), Tief (zwei). */
@Composable
fun DepthChips(selected: String, modifier: Modifier = Modifier, onSelect: (String) -> Unit) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("Tiefe", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        CHAT_DEPTHS.forEach { (id, n) -> FilterChip(selected == id, { onSelect(id) }, label = { Text(n) }) }
    }
}

val DEPTH_HELP = "Schnell: wenige gezielte Abfragen, offene Punkte werden nur benannt (≈ 3–10 Cent). " +
    "Gründlich: liest zentrale Quellen im Volltext, danach kritische Durchsicht mit Nachrecherche (≈ 20–60 Cent). " +
    "Tief: mehr Websuchen und Arbeitsschritte, zwei Durchsichten, Gegenbelege werden geprüft (≈ 0,50–1,50 €). Preise für Sonnet."

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ChatSettingsForm(vm: AppViewModel, cfg: ChatSettings) {
    val scope = rememberCoroutineScope()
    var enabled by rememberSaveable { mutableStateOf(cfg.enabled) }
    var model by rememberSaveable { mutableStateOf(cfg.model) }
    val effort = cfg.effort  // Denktiefe ergibt sich jetzt aus der Recherchetiefe
    var budget by rememberSaveable { mutableStateOf(cfg.dailyBudgetEur.toString().replace('.', ',')) }
    var rounds by rememberSaveable { mutableIntStateOf(cfg.maxRounds) }
    var web by rememberSaveable { mutableStateOf(cfg.webSearch) }
    var webMax by rememberSaveable { mutableIntStateOf(cfg.webSearchMax) }
    var depth by rememberSaveable { mutableStateOf(cfg.depth) }
    var msg by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
        Text(
            "Der Assistent liest Storys, Artikel, Transkripte, Analysen und Dossiers (kostenlos) und erstellt PDFs. " +
                "Neue Analysen, Dossier-Updates usw. führt er nur nach deiner Bestätigung mit Kostenangebot aus – diese zählen zum normalen Analyse-Budget.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Text("Heute verbraucht: ${euro(cfg.spentTodayEur, 3)} von ${euro(cfg.dailyBudgetEur)}", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp))
        Row(Modifier.fillMaxWidth().clickable { enabled = !enabled }.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Assistent aktiv", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            Switch(enabled, { enabled = it })
        }
        SectionLabel("Modell")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            MODEL_NAMES.forEach { (id, n) -> FilterChip(model == id, { model = id }, label = { Text(n) }) }
        }
        Text("Sonnet: gründliche Recherche für ≈ 3–8 Cent je Frage (längere Gespräche kosten mehr). Haiku: unter 1 Cent, aber oberflächlicher.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        SectionLabel("Recherchetiefe (Standard)")
        DepthChips(depth) { depth = it }
        Text(DEPTH_HELP + " Je Frage im Gespräch änderbar.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        SectionLabel("Websuche")
        Row(Modifier.fillMaxWidth().clickable { web = !web }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Im Web suchen", style = MaterialTheme.typography.bodyLarge)
                Text("Für Ereignisse ohne Parallax-Quelle und um Originale geteilter Artikel zu finden. Je Suche ≈ 3–5 Cent (1 Cent Suche + Lesen der Treffer).",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(web, { web = it })
        }
        if (web) {
            Text("Höchstens $webMax Suchen je Antwort", style = MaterialTheme.typography.bodyMedium)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf(2, 5, 10).forEach { n -> FilterChip(webMax == n, { webMax = n }, label = { Text("$n") }) }
            }
        }
        SectionLabel("Grenzen")
        NumField("Höchstens € pro Tag (nur Assistent)", budget, Modifier.fillMaxWidth()) { budget = it }
        Text("Max. Arbeitsschritte je Frage: $rounds (Schnell × 0,6, Tief × 1,5)", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 8.dp))
        androidx.compose.material3.Slider(rounds.toFloat(), { rounds = it.toInt() }, valueRange = 2f..20f, steps = 17)
        msg?.let { Text(it, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 8.dp)) }
        Button(
            onClick = {
                scope.launch {
                    val u = ChatSettingsUpdate(enabled, model, effort, budget.replace(',', '.').toDoubleOrNull()?.coerceIn(0.0, 20.0) ?: 0.5, rounds, web, webMax, depth)
                    msg = vm.saveChatSettings(u).fold({ "Gespeichert" }, { "Fehler: ${it.message}" })
                }
            },
            modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp),
        ) { Text("Speichern") }
    }
}

package net.jandev.parallax.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.StoryDetail
import net.jandev.parallax.data.TopicDetail
import java.io.File

/*
 * Teilen als Text (WhatsApp-Formatierung: *fett*, _kursiv_) in drei Stufen oder als PDF (vom Server erzeugt).
 * Links zeigen immer auf die Originalartikel – der Parallax-Server ist nur im eigenen Tailnet erreichbar.
 */

enum class ShareLevel { SHORT, LONG, FULL }

private const val FOOTER = "_Neutral zusammengefasst mit Parallax · KI-Analyse, bitte Quellen prüfen_"

private fun JsonElement.s(k: String): String? = ((this as? JsonObject)?.get(k) as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }
private fun JsonElement.strs(k: String): List<String> =
    ((this as? JsonObject)?.get(k) as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content?.takeIf { s -> s.isNotBlank() } } ?: emptyList()
private fun JsonElement.ids(): List<Long> =
    ((this as? JsonObject)?.get("article_ids") as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content?.toLongOrNull() } ?: emptyList()
private fun JsonObject.list(k: String): List<JsonElement> = (this[k] as? JsonArray)?.toList() ?: emptyList()
private fun JsonObject.str(k: String): String? = (this[k] as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }

private fun StringBuilder.section(title: String, items: List<String>) {
    if (items.isEmpty()) return
    append("\n*").append(title).append("*\n")
    items.forEach { append("• ").append(it).append('\n') }
}

private fun StringBuilder.block(title: String, text: String?) {
    if (text.isNullOrBlank()) return
    append("\n*").append(title).append("*\n").append(text).append('\n')
}

/** Quellen möglichst aus verschiedenen Bubbles wählen (vielfältige Perspektiven statt fünfmal dieselbe Seite). */
private fun <T> diverse(items: List<T>, bubbleOf: (T) -> Int, n: Int): List<T> {
    val out = mutableListOf<T>()
    val groups = items.groupBy(bubbleOf).values.map { it.toMutableList() }
    while (out.size < n && groups.any { it.isNotEmpty() }) groups.forEach { g -> if (g.isNotEmpty() && out.size < n) out += g.removeAt(0) }
    return out
}

/** Aussage mit Urheber; bei FULL zusätzlich die belegenden Quellen (Namen). */
private fun statement(e: JsonElement, sourceName: (Long) -> String?, full: Boolean): String? {
    val text = e.s("text") ?: e.s("event") ?: return null
    val by = e.s("by")?.let { " _(${it})_" } ?: ""
    val src = if (full) e.ids().mapNotNull(sourceName).distinct().takeIf { it.isNotEmpty() }?.joinToString(", ", " [", "]") ?: "" else ""
    return text + by + src
}

private fun StringBuilder.allSources(items: List<Triple<Int, String, String>>, bubbles: List<Bubble>, title: String) {
    // items: (bubbleId, "Quelle · Zeit – Titel", url)
    append("\n*").append(title).append("*\n")
    val by = items.groupBy { it.first }
    bubbles.forEach { b ->
        val lst = by[b.id] ?: return@forEach
        append("\n_").append(b.name).append("_\n")
        lst.forEach { (_, label, url) -> append("• ").append(label).append('\n').append("  ").append(url).append('\n') }
    }
}

fun storyShareText(s: StoryDetail, bubbles: List<Bubble>, level: ShareLevel): String = buildString {
    val a = s.analysis
    val full = level == ShareLevel.FULL
    val long = level != ShareLevel.SHORT
    val arts = s.articles.associateBy { it.id }
    val src: (Long) -> String? = { arts[it]?.sourceName }
    append('*').append(a?.neutralHeadline ?: s.headline).append("*\n")
    val basis = s.analysisBasis
    if (a != null && basis != null) {
        append("_KI-Analyse vom ${absoluteTime(a.createdAt)} · Grundlage: ${basisText(basis.articles, basis.sources, basis.oldest, basis.newest, basis.teasers)}")
        if (basis.newArticles > 0) append(" · seitdem ${basis.newArticles} neue Artikel (nicht berücksichtigt)")
        append("_\n")
    }
    if (full) {
        val tags = listOfNotNull(if (s.isTop) "Top-Story" else null, if (s.blindspotScore > 0) blindspotLabel(s.blindspotSide).replace(" · ", ": ") else null)
        append('_').append((tags + "${s.sourceCount} Quellen · ${s.articleCount} Artikel · ${relativeTime(s.lastUpdated)}").joinToString(" · ")).append("_\n")
        if (a != null && s.originalTitle != null) append("_Original: ").append(s.originalTitle).append("_\n")
        val cov = s.coverage.associateBy { it.bubbleId }
        section("Abdeckung nach Bubble", bubbles.map { b ->
            val c = cov[b.id]
            b.name + ": " + when {
                c != null && c.sourceCount > 0 -> "${c.sourceCount} ${if (c.sourceCount == 1) "Quelle" else "Quellen"} · ${(c.coverage * 100).toInt()} %"
                b.id in s.blindBubbleIds -> "Blindspot"
                else -> "–"
            }
        })
    }
    if (a != null) {
        if (full) block("Zusammenfassung", a.summary) else a.summary?.let { append('\n').append(it).append('\n') }
        section("Gesicherte Fakten", a.facts.mapNotNull { statement(it, src, full) }.let { if (long) it else it.take(4) })
        if (long) {
            section("Unbestätigte Behauptungen", a.claims.mapNotNull { statement(it, src, full) })
            section("Meinungen & Wertungen", a.opinions.mapNotNull { statement(it, src, full) })
            val names = bubbles.associate { it.slug to it.name }
            if (full) {
                if (a.framing.isNotEmpty()) append("\n*Framing je Bubble*\n")
                a.framing.forEach { f ->
                    append("\n_").append(names[f.s("bubble")] ?: f.s("bubble")).append("_\n")
                    f.s("emphasis")?.let { append("Schwerpunkt: ").append(it).append('\n') }
                    f.s("tone")?.let { append("Ton: ").append(it).append('\n') }
                    f.strs("wording").takeIf { it.isNotEmpty() }?.let { w -> append("Wortwahl: ").append(w.joinToString(", ") { "„$it“" }).append('\n') }
                    f.ids().mapNotNull(src).distinct().takeIf { it.isNotEmpty() }?.let { append("Quellen: ").append(it.joinToString(", ")).append('\n') }
                }
            } else {
                section("Wie die Bubbles berichten", a.framing.mapNotNull { f -> f.s("emphasis")?.let { "${names[f.s("bubble")] ?: f.s("bubble")}: $it" } })
            }
            block("Fehlender Kontext", a.missingContext)
        }
        if (full) append("\n_KI-Analyse: ").append(modelName(a.model)).append(" · ").append(absoluteTime(a.createdAt)).append("_\n")
    } else {
        s.articles.firstOrNull()?.lead?.let { append('\n').append(it.take(400)).append('\n') }
    }
    if (full) {
        allSources(s.articles.map { Triple(it.bubbleId, "${it.sourceName} · ${relativeTime(it.publishedAt)} – ${it.title}", it.url) }, bubbles, "Originalquellen")
    } else {
        val byId = bubbles.associateBy { it.id }
        val covered = s.coverage.filter { it.sourceCount > 0 }.mapNotNull { byId[it.bubbleId]?.name }
        append("\n_").append("${s.sourceCount} Quellen aus ${covered.size} von ${bubbles.size} Bubbles")
        if (s.blindspotScore > 0) append(" · ").append(blindspotLabel(s.blindspotSide).replace(" · ", ": "))
        append("_\n")
        val pick = diverse(s.articles, { it.bubbleId }, if (long) 8 else 3)
        if (pick.isNotEmpty()) {
            append("\n*Quellen*\n")
            pick.forEach { append(it.sourceName).append(": ").append(it.url).append('\n') }
        }
    }
    append('\n').append(FOOTER)
}

fun topicShareText(t: TopicDetail, bubbles: List<Bubble>, level: ShareLevel): String = buildString {
    val r = t.result ?: return@buildString
    val full = level == ShareLevel.FULL
    val long = level != ShareLevel.SHORT
    val arts = t.articles.associateBy { it.id }
    val src: (Long) -> String? = { arts[it]?.sourceName }
    val names = bubbles.associate { it.slug to it.name }
    append('*').append(r.str("title") ?: t.query).append("*\n")
    append("_Themen-Analyse „${t.query}“ vom ${absoluteTime(t.freshness?.analyzedAt ?: t.finishedAt ?: t.createdAt)} · ${t.days} Tage · ")
    t.freshness?.let { f -> append("Grundlage: ").append(basisText(f.articles, f.sources, f.oldest, f.newest, f.teasers)) } ?: append("${t.articles.size} Artikel")
    if (full) append(" · ").append(modelName(t.model))
    t.freshness?.newArticles?.takeIf { it > 0 }?.let { append(" · seitdem $it neue Artikel (nicht berücksichtigt)") }
    append("_\n")
    if (full) block("Überblick", r.str("overview")) else r.str("overview")?.let { append('\n').append(it).append('\n') }
    block("Aktueller Stand", r.str("current_state"))
    if (long) section("Zeitachse", r.list("timeline").mapNotNull { e -> statement(e, src, full)?.let { ev -> e.s("date")?.let { "*$it* $ev" } ?: ev } })
    section("Gesicherte Fakten", r.list("facts").mapNotNull { statement(it, src, full) }.let { if (long) it else it.take(5) })
    if (long) {
        section("Unbestätigte Behauptungen", r.list("claims").mapNotNull { statement(it, src, full) })
        if (full) section("Meinungen & Wertungen", r.list("opinions").mapNotNull { statement(it, src, true) })
        if (full) {
            val views = r.list("bubble_views")
            if (views.isNotEmpty()) append("\n*Sicht der Bubbles*\n")
            views.forEach { v ->
                append("\n_").append(names[v.s("bubble")] ?: v.s("bubble")).append("_\n")
                listOf("Darstellung" to "summary", "Betont" to "emphasis", "Lässt weg" to "omissions", "Ton" to "tone").forEach { (l, k) ->
                    v.s(k)?.let { append(l).append(": ").append(it).append('\n') }
                }
            }
            section("Blindspots", r.list("blindspots").mapNotNull { b ->
                statement(b, src, true)?.let { txt -> b.strs("missing_in").takeIf { it.isNotEmpty() }?.let { m -> "$txt – fehlt in: ${m.joinToString(", ") { names[it] ?: it }}" } ?: txt }
            })
        } else {
            section("Sicht der Bubbles", r.list("bubble_views").mapNotNull { v -> v.s("summary")?.let { "${names[v.s("bubble")] ?: v.s("bubble")}: $it" } })
        }
        section("Offene Fragen", r.list("open_questions").mapNotNull { (it as? JsonPrimitive)?.content })
        if (full) block("Fehlender Kontext", r.str("missing_context"))
    }
    if (full) {
        allSources(t.articles.map { Triple(it.bubbleId, "${it.sourceName} · ${relativeTime(it.publishedAt)} – ${it.title}", it.url) }, bubbles, "Ausgewertete Artikel")
    } else {
        val cited = r.list("facts").flatMap { it.ids() }.distinct()
        val ordered = cited.mapNotNull { arts[it] } + t.articles.filter { it.id !in cited }
        val pick = diverse(ordered, { it.bubbleId }, if (long) 8 else 3)
        if (pick.isNotEmpty()) {
            append("\n*Quellen*\n")
            pick.forEach { append(it.sourceName).append(": ").append(it.url).append('\n') }
        }
    }
    append('\n').append(FOOTER)
}

fun dossierShareText(d: net.jandev.parallax.data.DossierDetail, bubbles: List<Bubble>, level: ShareLevel): String = buildString {
    val v = d.current ?: return@buildString
    val full = level == ShareLevel.FULL
    val long = level != ShareLevel.SHORT
    val arts = d.articles.associateBy { it.id }
    val src: (Long) -> String? = { arts[it]?.sourceName }
    val names = bubbles.associate { it.slug to it.name }
    val neu: (JsonElement) -> String = { if (v.version > 1 && it.s("new") == "true") "🆕 " else "" }
    append("*Dossier: ").append(d.name).append("*\n")
    append("_Stand ${v.version} vom ${absoluteTime(v.createdAt)} · ${v.newArticleCount} neue Artikel")
    if (full) append(" · ").append(modelName(v.model))
    if (v.version == d.versions.firstOrNull()?.version && d.newSinceCurrent > 0) append(" · seitdem ${d.newSinceCurrent} neue Artikel im Ticker")
    append("_\n\n").append(v.statusSummary).append('\n')
    section(if (v.version == 1) "Wichtigste Entwicklungen" else "Neu seit dem letzten Stand", v.changesSinceLast.mapNotNull { statement(it, src, full) })
    section("Gesicherte Fakten", v.confirmedFacts.mapNotNull { f -> statement(f, src, full)?.let { neu(f) + it } }.let { if (long) it else it.take(5) })
    if (long) {
        if (v.contestedNarratives.isNotEmpty()) append("\n*Umstrittene Narrative*\n")
        v.contestedNarratives.forEach { n ->
            append("\n• ").append(neu(n)).append(n.s("claim") ?: "").append('\n')
            (n as? JsonObject)?.list("positions")?.forEach { p -> append("   _").append(names[p.s("bubble")] ?: p.s("bubble")).append(":_ ").append(p.s("position") ?: "").append('\n') }
        }
        section("Zeitachse", v.timeline.reversed().let { if (full) it else it.take(8) }.mapNotNull { e -> statement(e, src, full)?.let { ev -> neu(e) + (e.s("date")?.let { "*$it* $ev" } ?: ev) } })
        section("Offene Fragen", v.openQuestions)
    }
    if (full) {
        allSources(d.articles.map { Triple(it.bubbleId, "${it.sourceName} · ${relativeTime(it.publishedAt)} – ${it.title}", it.url) }, bubbles, "Quellen dieses Stands")
    } else {
        val cited = v.changesSinceLast.flatMap { it.ids() }.distinct()
        val ordered = cited.mapNotNull { arts[it] } + d.articles.filter { it.id !in cited }
        val pick = diverse(ordered, { it.bubbleId }, if (long) 8 else 3)
        if (pick.isNotEmpty()) {
            append("\n*Quellen*\n")
            pick.forEach { append(it.sourceName).append(": ").append(it.url).append('\n') }
        }
    }
    append('\n').append(FOOTER)
}

private val WHATSAPP = listOf("com.whatsapp", "com.whatsapp.w4b")

private fun launch(ctx: Context, send: Intent, whatsapp: Boolean) {
    if (whatsapp) {
        for (pkg in WHATSAPP) {
            try {
                ctx.startActivity(Intent(send).setPackage(pkg)); return
            } catch (_: ActivityNotFoundException) {
            }
        }
    }
    ctx.startActivity(Intent.createChooser(send, "Teilen"))
}

fun shareText(ctx: Context, subject: String, text: String, whatsapp: Boolean = false) =
    launch(ctx, Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, subject).putExtra(Intent.EXTRA_TEXT, text), whatsapp)

private fun pdfUri(ctx: Context, name: String, bytes: ByteArray): Uri {
    val dir = File(ctx.cacheDir, "exports").apply { mkdirs() }
    dir.listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 86_400_000 }?.forEach { it.delete() }  // alte Exporte aufräumen
    val f = File(dir, name).apply { writeBytes(bytes) }
    return FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", f)
}

fun sharePdf(ctx: Context, name: String, bytes: ByteArray, subject: String, whatsapp: Boolean) {
    val uri = pdfUri(ctx, name, bytes)
    val send = Intent(Intent.ACTION_SEND).setType("application/pdf").putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_SUBJECT, subject)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    launch(ctx, send, whatsapp)
}

/** Bild (z. B. Faktenkarte) teilen – an TikTok, Instagram, Galerie … */
fun shareImage(ctx: Context, name: String, bytes: ByteArray, subject: String) {
    val uri = pdfUri(ctx, name, bytes)
    val send = Intent(Intent.ACTION_SEND).setType("image/png").putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_SUBJECT, subject)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    launch(ctx, send, whatsapp = false)
}

/** Beliebige Datei teilen (z. B. Untertitel als .srt). */
fun shareFile(ctx: Context, name: String, bytes: ByteArray, mime: String, subject: String) {
    val uri = pdfUri(ctx, name, bytes)
    val send = Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_SUBJECT, subject)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    launch(ctx, send, whatsapp = false)
}

/** Video (bereits im Export-Cache) teilen, z. B. an TikTok, Instagram oder YouTube. */
fun shareVideo(ctx: Context, file: File, subject: String) {
    val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", file)
    val send = Intent(Intent.ACTION_SEND).setType("video/mp4").putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_SUBJECT, subject)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    launch(ctx, send, whatsapp = false)
}

/** Mehrere Bilder auf einmal teilen (z. B. Instagram-Carousel). */
fun shareImages(ctx: Context, files: List<Pair<String, ByteArray>>, subject: String) {
    val uris = ArrayList(files.map { (n, b) -> pdfUri(ctx, n, b) })
    val send = Intent(Intent.ACTION_SEND_MULTIPLE).setType("image/png").putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
        .putExtra(Intent.EXTRA_SUBJECT, subject).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    launch(ctx, send, whatsapp = false)
}

fun openPdf(ctx: Context, name: String, bytes: ByteArray) {
    val view = Intent(Intent.ACTION_VIEW).setDataAndType(pdfUri(ctx, name, bytes), "application/pdf").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    try {
        ctx.startActivity(view)
    } catch (_: ActivityNotFoundException) {
        Toast.makeText(ctx, "Keine App zum Anzeigen von PDFs gefunden", Toast.LENGTH_LONG).show()
    }
}

/**
 * Teilen-Menü: Text in drei Stufen (Kurz / Ausführlich / Vollständig = alles wie in der App) oder als PDF,
 * jeweils direkt an WhatsApp oder über die Systemauswahl; PDF zusätzlich öffnen (zum Ansehen/Speichern).
 */
@Composable
fun ShareMenu(subject: String, pdf: (suspend () -> Pair<String, ByteArray>)?, onCreator: (() -> Unit)? = null, build: (ShareLevel) -> String) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var open by remember { mutableStateOf(false) }
    fun withPdf(action: (String, ByteArray) -> Unit) {
        val p = pdf ?: return
        Toast.makeText(ctx, "PDF wird erstellt …", Toast.LENGTH_SHORT).show()
        scope.launch { runCatching { p() }.onSuccess { (n, b) -> action(n, b) }.onFailure { Toast.makeText(ctx, "PDF fehlgeschlagen: ${it.message}", Toast.LENGTH_LONG).show() } }
    }
    Box {
        IconButton(onClick = { open = true }) { Icon(Icons.Filled.Share, "Teilen") }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            @Composable
            fun header(t: String) = Text(t, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = androidx.compose.ui.Modifier.padding(horizontal = 12.dp, vertical = 6.dp))
            @Composable
            fun item(t: String, f: () -> Unit) = DropdownMenuItem(text = { Text(t) }, onClick = { open = false; f() })
            if (onCreator != null) {
                item("Für Video aufbereiten (Skript & Karten)") { onCreator() }
                HorizontalDivider()
            }
            header("An WhatsApp")
            item("Kurzfassung") { shareText(ctx, subject, build(ShareLevel.SHORT), whatsapp = true) }
            item("Vollständig (wie in der App)") { shareText(ctx, subject, build(ShareLevel.FULL), whatsapp = true) }
            if (pdf != null) item("Als PDF") { withPdf { n, b -> sharePdf(ctx, n, b, subject, whatsapp = true) } }
            HorizontalDivider()
            header("Teilen …")
            item("Kurzfassung") { shareText(ctx, subject, build(ShareLevel.SHORT)) }
            item("Ausführlich") { shareText(ctx, subject, build(ShareLevel.LONG)) }
            item("Vollständig (wie in der App)") { shareText(ctx, subject, build(ShareLevel.FULL)) }
            if (pdf != null) {
                item("Als PDF") { withPdf { n, b -> sharePdf(ctx, n, b, subject, whatsapp = false) } }
                HorizontalDivider()
                item("PDF öffnen / speichern") { withPdf { n, b -> openPdf(ctx, n, b) } }
            }
        }
    }
}

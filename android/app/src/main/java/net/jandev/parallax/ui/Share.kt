package net.jandev.parallax.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Box
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.StoryDetail
import net.jandev.parallax.data.TopicDetail

/*
 * Teilen als Text (WhatsApp-Formatierung: *fett*, _kursiv_). Links zeigen immer auf die Originalartikel –
 * der Parallax-Server ist nur im eigenen Tailnet erreichbar und für Empfänger nutzlos.
 */

private const val FOOTER = "_Neutral zusammengefasst mit Parallax · KI-Analyse, bitte Quellen prüfen_"

private fun JsonElement.s(k: String): String? = ((this as? JsonObject)?.get(k) as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }
private fun JsonElement.ids(): List<Long> =
    ((this as? JsonObject)?.get("article_ids") as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content?.toLongOrNull() } ?: emptyList()
private fun JsonObject.list(k: String): List<JsonElement> = (this[k] as? JsonArray)?.toList() ?: emptyList()
private fun JsonObject.str(k: String): String? = (this[k] as? JsonPrimitive)?.content?.takeIf { it.isNotBlank() }

private fun StringBuilder.section(title: String, items: List<String>) {
    if (items.isEmpty()) return
    append("\n*").append(title).append("*\n")
    items.forEach { append("• ").append(it).append('\n') }
}

/** Quellen möglichst aus verschiedenen Bubbles wählen (vielfältige Perspektiven statt fünfmal dieselbe Seite). */
private fun <T> diverse(items: List<T>, bubbleOf: (T) -> Int, n: Int): List<T> {
    val out = mutableListOf<T>()
    items.groupBy(bubbleOf).values.map { it.toMutableList() }.let { groups ->
        while (out.size < n && groups.any { it.isNotEmpty() }) groups.forEach { g -> if (g.isNotEmpty() && out.size < n) out += g.removeAt(0) }
    }
    return out
}

fun storyShareText(s: StoryDetail, bubbles: List<Bubble>, long: Boolean): String = buildString {
    val a = s.analysis
    append('*').append(a?.neutralHeadline ?: s.headline).append("*\n")
    a?.summary?.let { append('\n').append(it).append('\n') }
        ?: s.articles.firstOrNull()?.lead?.let { append('\n').append(it.take(400)).append('\n') }
    if (a != null) {
        section("Gesicherte Fakten", a.facts.mapNotNull { it.s("text") }.let { if (long) it else it.take(4) })
        if (long) {
            section("Unbestätigt", a.claims.mapNotNull { c -> c.s("text")?.let { t -> c.s("by")?.let { "$t _(${it})_" } ?: t } })
            section("Meinungen", a.opinions.mapNotNull { c -> c.s("text")?.let { t -> c.s("by")?.let { "$t _(${it})_" } ?: t } })
            val names = bubbles.associate { it.slug to it.name }
            section("Wie die Bubbles berichten", a.framing.mapNotNull { f -> f.s("emphasis")?.let { "${names[f.s("bubble")] ?: f.s("bubble")}: $it" } })
            a.missingContext?.let { section("Fehlender Kontext", listOf(it)) }
        }
    }
    val byId = bubbles.associateBy { it.id }
    val covered = s.coverage.filter { it.sourceCount > 0 }.mapNotNull { byId[it.bubbleId]?.name }
    append("\n_").append("${s.sourceCount} Quellen aus ${covered.size} von ${bubbles.size} Bubbles")
    if (s.blindspotScore > 0) append(" · ").append(blindspotLabel(s.blindspotSide).replace(" · ", ": "))
    append("_\n")
    val src = diverse(s.articles, { it.bubbleId }, if (long) 8 else 3)
    if (src.isNotEmpty()) {
        append("\n*Quellen*\n")
        src.forEach { append(it.sourceName).append(": ").append(it.url).append('\n') }
    }
    append('\n').append(FOOTER)
}

fun topicShareText(t: TopicDetail, bubbles: List<Bubble>, long: Boolean): String = buildString {
    val r = t.result ?: return@buildString
    append('*').append(r.str("title") ?: t.query).append("*\n")
    append("_Themen-Analyse über ${t.days} Tage, ${t.articles.size} Artikel_\n")
    r.str("overview")?.let { append('\n').append(it).append('\n') }
    r.str("current_state")?.let { section("Aktueller Stand", listOf(it)) }
    section("Gesicherte Fakten", r.list("facts").mapNotNull { it.s("text") }.let { if (long) it else it.take(5) })
    if (long) {
        section("Zeitachse", r.list("timeline").mapNotNull { e -> e.s("event")?.let { ev -> e.s("date")?.let { "$it: $ev" } ?: ev } })
        section("Unbestätigt", r.list("claims").mapNotNull { c -> c.s("text")?.let { t2 -> c.s("by")?.let { "$t2 _(${it})_" } ?: t2 } })
        val names = bubbles.associate { it.slug to it.name }
        section("Sicht der Bubbles", r.list("bubble_views").mapNotNull { v ->
            (v.s("view") ?: v.s("summary") ?: v.s("narrative"))?.let { "${names[v.s("bubble")] ?: v.s("bubble")}: $it" }
        })
        section("Offene Fragen", r.list("open_questions").mapNotNull { (it as? JsonPrimitive)?.content })
    }
    // Quellen: zuerst die, auf die sich die Fakten stützen
    val cited = r.list("facts").flatMap { it.ids() }.distinct()
    val arts = t.articles.associateBy { it.id }
    val ordered = cited.mapNotNull { arts[it] } + t.articles.filter { it.id !in cited }
    val src = diverse(ordered, { it.bubbleId }, if (long) 8 else 3)
    if (src.isNotEmpty()) {
        append("\n*Quellen*\n")
        src.forEach { append(it.sourceName).append(": ").append(it.url).append('\n') }
    }
    append('\n').append(FOOTER)
}

fun shareText(ctx: Context, subject: String, text: String, whatsapp: Boolean = false) {
    val send = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, subject)
        putExtra(Intent.EXTRA_TEXT, text)
    }
    if (whatsapp) {
        for (pkg in listOf("com.whatsapp", "com.whatsapp.w4b")) {
            try {
                ctx.startActivity(Intent(send).setPackage(pkg))
                return
            } catch (_: ActivityNotFoundException) {
            }
        }
    }
    ctx.startActivity(Intent.createChooser(send, "Teilen"))
}

/** Teilen-Knopf mit Auswahl: kurz / ausführlich / direkt an WhatsApp. */
@Composable
fun ShareMenu(subject: String, build: (long: Boolean) -> String) {
    val ctx = LocalContext.current
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) { Icon(Icons.Filled.Share, "Teilen") }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(text = { Text("An WhatsApp (Kurzfassung)") }, onClick = { open = false; shareText(ctx, subject, build(false), whatsapp = true) })
            DropdownMenuItem(text = { Text("An WhatsApp (ausführlich)") }, onClick = { open = false; shareText(ctx, subject, build(true), whatsapp = true) })
            DropdownMenuItem(text = { Text("Teilen … (Kurzfassung)") }, onClick = { open = false; shareText(ctx, subject, build(false)) })
            DropdownMenuItem(text = { Text("Teilen … (ausführlich)") }, onClick = { open = false; shareText(ctx, subject, build(true)) })
        }
    }
}

package net.jandev.parallax.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

private val URL_RE = Regex("""https?://\S+""")

/** Geteilten Text in Behauptung und Herkunfts-Link aufteilen (z. B. „Text … https://vm.tiktok.com/…“). */
fun splitShared(text: String): Pair<String, String> {
    val url = URL_RE.find(text)?.value.orEmpty()
    val claim = text.replace(url, "").trim().trim('"', '\'', '„', '“', '‚', '‘', '-', '–', ':').trim()
    return claim to url
}

/** „Behauptung prüfen“: Aussage eingeben oder aus einer anderen App teilen → Prüfung durch den Recherche-Assistenten. */
@Composable
fun ClaimScreen(vm: AppViewModel, draft: String, onBack: () -> Unit, onStarted: () -> Unit) {
    val (c0, s0) = splitShared(draft)
    var claim by rememberSaveable(draft) { mutableStateOf(c0) }
    var source by rememberSaveable(draft) { mutableStateOf(s0) }
    var depth by rememberSaveable { mutableStateOf("gruendlich") }
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Scaffold(topBar = { SimpleTopBar("Behauptung prüfen", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            Text(
                "Gib eine Aussage ein, z. B. aus einem Video, Post oder einer Rede. Der Recherche-Assistent zerlegt sie in prüfbare Teile und sucht Belege: " +
                    "amtliche Statistik, Abstimmungen, Studien, Faktenchecks und Berichte aus allen Bubbles.",
                style = MaterialTheme.typography.bodyMedium,
            )
            Spacer(Modifier.height(12.dp))
            OutlinedTextField(claim, { claim = it }, Modifier.fillMaxWidth(), label = { Text("Behauptung") }, minLines = 3)
            OutlinedTextField(
                source, { source = it }, Modifier.fillMaxWidth().padding(top = 8.dp),
                label = { Text("Herkunft (optional)") }, placeholder = { Text("Link oder z. B. „TikTok, @kanal“") }, singleLine = true,
            )
            DepthChips(depth, Modifier.padding(top = 8.dp)) { depth = it }
            Text(DEPTH_HELP, style = MaterialTheme.typography.bodySmall, color = muted)
            Spacer(Modifier.height(12.dp))
            Button(
                onClick = { vm.checkClaim(claim.trim(), source.trim().ifBlank { null }, depth); onStarted() },
                enabled = claim.trim().length >= 10, modifier = Modifier.fillMaxWidth(),
            ) { Text("Prüfen") }
            Spacer(Modifier.height(12.dp))
            Text(
                "Ergebnis: Einordnung (stimmt … falsch / nicht überprüfbar), Teilaussagen, Kontext und Belege nach Beweiskraft – jeweils mit Links. " +
                    "Mit Haiku deutlich günstiger, aber oberflächlicher.",
                style = MaterialTheme.typography.bodySmall, color = muted,
            )
            Text(
                "Tipp: In TikTok, Instagram, X oder dem Browser „Teilen → Parallax“ wählen – der Text landet direkt hier.",
                style = MaterialTheme.typography.bodySmall, color = muted, modifier = Modifier.padding(top = 6.dp),
            )
        }
    }
}

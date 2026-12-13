package net.jandev.parallax.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.background
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.ServerConfig

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(vm: AppViewModel, onBack: () -> Unit, onSources: () -> Unit, onLlm: () -> Unit, onUsage: () -> Unit, onGrouping: () -> Unit, onMedia: () -> Unit, onChat: () -> Unit = {}, onBriefings: () -> Unit = {}, onSystem: () -> Unit = {}) {
    val server by vm.server.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    var url by remember(server) { mutableStateOf(server?.url ?: "") }
    var token by remember(server) { mutableStateOf(server?.token ?: "") }
    var status by remember { mutableStateOf<String?>(null) }

    // Server-Felder nur aufklappen, wenn nötig – im Alltag braucht man sie selten
    var serverOpen by remember(server) { mutableStateOf(server?.isComplete != true) }

    Scaffold(topBar = { SimpleTopBar("Einstellungen", onBack) }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().verticalScroll(androidx.compose.foundation.rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 24.dp)) {
            SectionLabel("Inhalte")
            NavRow(Icons.AutoMirrored.Filled.List, "Quellen", "Aktivieren, Vorschläge, per URL hinzufügen", onSources)
            NavRow(Icons.Filled.PlayArrow, "Bilder, Videos & Transkripte", "Vorschaubilder, YouTube-Anmeldung, Whisper", onMedia)
            SectionLabel("KI & Budget")
            NavRow(Icons.Filled.Build, "Modelle & Budget", "Modelle, Denktiefe, Tages- und Monatsbudget", onLlm)
            NavRow(Icons.Filled.Menu, "Themen-Gruppierung", "Startseite: Zeitplan, Modell, Tagesbudget", onGrouping)
            NavRow(ListenIcon, "Audio-Briefings", "Zeitplan, Länge, Umfang, Tagesbudget", onBriefings)
            NavRow(ChatIcon, "Recherche-Assistent", "Modell, Recherchetiefe, Websuche, Tagesbudget", onChat)
            SectionLabel("Betrieb")
            NavRow(Icons.Filled.DateRange, "Verbrauch", "Kosten und Tokens heute, im Monat, je Aufruf", onUsage)
            NavRow(Icons.Filled.Info, "System & Daten", "Status, Fehler, Speicher, Backups, Fristen", onSystem)

            SectionLabel("Verbindung")
            NavRow(
                Icons.Filled.Lock, "Server",
                if (server?.isComplete == true) server?.url.orEmpty() else "Noch nicht eingerichtet",
                onClick = { serverOpen = !serverOpen }, expanded = serverOpen,
            )
            if (serverOpen) {
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(url, { url = it }, label = { Text("Server-URL") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(token, { token = it }, label = { Text("API-Token") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    visualTransformation = PasswordVisualTransformation())
                Spacer(Modifier.height(12.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedButton(onClick = { scope.launch { status = "Teste …"; status = vm.testServer(ServerConfig(url, token)) } }) { Text("Testen") }
                    Button(onClick = { vm.saveServer(ServerConfig(url, token)); status = "Gespeichert" }) { Text("Speichern") }
                }
                status?.let { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp)) }
            }
        }
    }
}

/** Menüzeile mit Symbol, Titel, Kurzbeschreibung und Pfeil (bzw. Auf-/Zuklapp-Pfeil). */
@Composable
private fun NavRow(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, subtitle: String, onClick: () -> Unit, expanded: Boolean? = null) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(22.dp))
        Spacer(Modifier.size(16.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        }
        Icon(
            when (expanded) { null -> Icons.AutoMirrored.Filled.KeyboardArrowRight; true -> Icons.Filled.KeyboardArrowUp; false -> Icons.Filled.KeyboardArrowDown },
            null, tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SimpleTopBar(title: String, onBack: () -> Unit, actions: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit = {}) {
    TopAppBar(
        title = { Text(title, style = MaterialTheme.typography.titleLarge, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) },
        navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zurück") } },
        actions = actions,
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
    )
}


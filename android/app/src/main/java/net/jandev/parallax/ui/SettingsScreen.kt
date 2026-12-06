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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import net.jandev.parallax.data.ServerConfig

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(vm: AppViewModel, onBack: () -> Unit, onSources: () -> Unit, onLlm: () -> Unit, onUsage: () -> Unit, onGrouping: () -> Unit) {
    val server by vm.server.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    var url by remember(server) { mutableStateOf(server?.url ?: "") }
    var token by remember(server) { mutableStateOf(server?.token ?: "") }
    var status by remember { mutableStateOf<String?>(null) }

    Scaffold(topBar = { SimpleTopBar("Einstellungen", onBack) }) { pad ->
        Column(Modifier.padding(pad).padding(horizontal = 16.dp).fillMaxSize()) {
            SectionLabel("Server")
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

            SectionLabel("Inhalte")
            NavRow("Quellen", "Aktivieren, deaktivieren, Status prüfen", onSources)
            SectionLabel("LLM & Budget")
            NavRow("Modelle & Budget", "Haupt-/Fallback-Modell, Effort, Tages- und Monatsbudget", onLlm)
            NavRow("Themen-Gruppierung (Startseite)", "An/aus, Modell, Zeitplan, eigenes Tagesbudget, Dubletten", onGrouping)
            NavRow("Verbrauch", "Kosten und Tokens heute, im Monat und je Aufruf", onUsage)
        }
    }
}

@Composable
private fun NavRow(title: String, subtitle: String, onClick: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 12.dp)) {
        Text(title, style = MaterialTheme.typography.bodyLarge)
        Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SimpleTopBar(title: String, onBack: () -> Unit, actions: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit = {}) {
    TopAppBar(
        title = { Text(title, style = MaterialTheme.typography.titleLarge) },
        navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zurück") } },
        actions = actions,
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.background),
    )
}

@Composable
fun SourcesScreen(vm: AppViewModel, onBack: () -> Unit) {
    val sources by vm.sources.collectAsStateWithLifecycle()
    val bubbles by vm.bubbles.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadSources() }
    Scaffold(topBar = { SimpleTopBar("Quellen", onBack) }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (val s = sources) {
                Load.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                is Load.Err -> Text(s.message, Modifier.padding(24.dp), color = MaterialTheme.colorScheme.error)
                is Load.Ok -> LazyColumn(Modifier.padding(horizontal = 16.dp)) {
                    bubbles.forEach { b ->
                        val list = s.value.filter { it.bubbleId == b.id }
                        if (list.isEmpty()) return@forEach
                        item(key = "b${b.id}") { SectionLabel(b.name) }
                        items(list, key = { it.id }) { src ->
                            Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                                val ok = src.healthStatus != "error"
                                Box(Modifier.size(8.dp).clip(CircleShape).background(if (!src.active) MaterialTheme.colorScheme.outline else if (ok) Color(0xFF59A14F) else MaterialTheme.colorScheme.error))
                                Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                                    Text(src.name, style = MaterialTheme.typography.bodyLarge)
                                    Text(
                                        buildString {
                                            append("${src.articleCount24h} Artikel/24 h")
                                            if (src.paywall != "none") append(" · Paywall ${src.paywall}")
                                            if (!ok) append(" · Fehler")
                                        },
                                        style = MaterialTheme.typography.bodySmall,
                                        color = if (ok) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error,
                                    )
                                }
                                Switch(checked = src.active, onCheckedChange = { vm.toggleSource(src) })
                            }
                        }
                    }
                }
            }
        }
    }
}

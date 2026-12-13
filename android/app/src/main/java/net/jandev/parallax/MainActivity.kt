package net.jandev.parallax

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.navigationBars
import net.jandev.parallax.ui.AppViewModel
import net.jandev.parallax.ui.FeedScreen
import net.jandev.parallax.ui.LlmSettingsScreen
import net.jandev.parallax.ui.UsageScreen
import net.jandev.parallax.ui.ParallaxTheme
import net.jandev.parallax.ui.SettingsScreen
import net.jandev.parallax.ui.SourcesScreen
import net.jandev.parallax.ui.StoryScreen
import net.jandev.parallax.ui.TopicDetailScreen
import net.jandev.parallax.ui.TopicNewScreen
import net.jandev.parallax.ui.HistoryScreen
import net.jandev.parallax.ui.LibraryScreen
import net.jandev.parallax.ui.DossierDetailScreen
import net.jandev.parallax.ui.DossierEditScreen
import net.jandev.parallax.ui.DossierListScreen
import net.jandev.parallax.ui.GroupScreen
import net.jandev.parallax.ui.GroupingSettingsScreen
import net.jandev.parallax.ui.TopicSettingsScreen

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()
    /** Ziel aus Benachrichtigungen (Player, Briefing). */
    private val pending = kotlinx.coroutines.flow.MutableStateFlow<Pair<String, Long>?>(null)

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private val shared = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)

    private fun handle(intent: android.content.Intent?) {
        if (intent?.action == android.content.Intent.ACTION_SEND && intent.type?.startsWith("text/") == true) {
            // „Teilen → Parallax“ aus anderen Apps: Text als zu prüfende Behauptung
            val text = listOfNotNull(intent.getStringExtra(android.content.Intent.EXTRA_SUBJECT), intent.getStringExtra(android.content.Intent.EXTRA_TEXT))
                .distinct().joinToString(" ").trim()
            if (text.isNotEmpty()) shared.value = text
            intent.action = null
            return
        }
        val open = intent?.getStringExtra(EXTRA_OPEN) ?: return
        pending.value = open to intent.getLongExtra(EXTRA_ID, -1L)
        intent.removeExtra(EXTRA_OPEN)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        net.jandev.parallax.audio.Tts.init(this)
        net.jandev.parallax.audio.Tts.onFinished = null
        net.jandev.parallax.audio.BriefingWorker.schedule(this)
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED
        ) requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 1)
        handle(intent)
        setContent {
            coil3.compose.setSingletonImageLoaderFactory { ctx -> net.jandev.parallax.ui.parallaxImageLoader(ctx) }
            val showImages by vm.showImages.collectAsState()
            androidx.compose.runtime.LaunchedEffect(showImages) { net.jandev.parallax.ui.ImagePrefs.show = showImages }
            ParallaxTheme {
                val nav = rememberNavController()
                // „Fragen“ aus Story/Thema/Dossier/Dachthema: neues Gespräch mit Bezug
                fun ask(kind: String, id: Long, title: String) {
                    vm.openChat(null, mapOf("kind" to kind, "id" to id.toString(), "title" to title)); nav.navigate("chat")
                }
                val target by pending.collectAsState()
                androidx.compose.runtime.LaunchedEffect(target) {
                    val (open, id) = target ?: return@LaunchedEffect
                    pending.value = null
                    when (open) {
                        "player" -> nav.navigate("player") { launchSingleTop = true }
                        "briefing" -> { if (id > 0) vm.playBriefing(id); nav.navigate("player") { launchSingleTop = true } }
                        "dossier" -> if (id > 0) { vm.openDossier(id); nav.navigate("dossier") }
                        "creator" -> if (id > 0) nav.navigate("creator_out/$id")
                    }
                }
                val claimDraftState = androidx.compose.runtime.saveable.rememberSaveable { androidx.compose.runtime.mutableStateOf("") }
                var claimDraft by claimDraftState
                val sharedText by shared.collectAsState()
                androidx.compose.runtime.LaunchedEffect(sharedText) {
                    val txt = sharedText ?: return@LaunchedEffect
                    shared.value = null
                    claimDraft = txt
                    nav.navigate("claim") { launchSingleTop = true }
                }
                fun checkClaim(text: String) { claimDraft = text; nav.navigate("claim") }
                val speechError by vm.speechError.collectAsState()
                val ctx = androidx.compose.ui.platform.LocalContext.current
                androidx.compose.runtime.LaunchedEffect(speechError) {
                    speechError?.let { android.widget.Toast.makeText(ctx, it, android.widget.Toast.LENGTH_LONG).show(); vm.clearSpeechError() }
                }
                val tts by net.jandev.parallax.audio.Tts.state.collectAsState()
                val route = nav.currentBackStackEntryAsState().value?.destination?.route
                val showMini = tts.doc != null && route != "player"
                androidx.compose.foundation.layout.Column(androidx.compose.ui.Modifier.fillMaxSize()) {
                androidx.compose.foundation.layout.Box(
                    androidx.compose.ui.Modifier.weight(1f).let {
                        if (showMini) it.consumeWindowInsets(androidx.compose.foundation.layout.WindowInsets.navigationBars) else it
                    },
                ) {
                NavHost(nav, startDestination = "feed") {
                    composable("feed") {
                        FeedScreen(
                            vm,
                            onOpen = { id -> vm.openStory(id); nav.navigate("story") },
                            onSettings = { nav.navigate("settings") },
                            onLibrary = { nav.navigate("library") },
                            onUsage = { nav.navigate("usage") },
                            onDossiers = { nav.navigate("dossiers") },
                            onOpenGroup = { id, label -> vm.openGroup(id); nav.navigate("group/${android.net.Uri.encode(label)}") },
                            onGroupingSettings = { nav.navigate("grouping") },
                            onChat = { nav.navigate("chats") },
                            onBriefings = { nav.navigate("briefings") },
                            onPlayer = { nav.navigate("player") },
                            onOpenActor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) },
                            onEgo = { n, d -> nav.navigate("actor_network/" + android.net.Uri.encode(n) + "/$d") },
                            onNetworkFull = { nav.navigate("network_all") },
                        )
                    }
                    composable("network_all") {
                        androidx.compose.material3.Scaffold(topBar = { net.jandev.parallax.ui.SimpleTopBar("Netzwerk aller Akteure", { nav.popBackStack() }) }) { pad ->
                            androidx.compose.foundation.layout.Box(androidx.compose.ui.Modifier.padding(pad)) {
                                net.jandev.parallax.ui.GlobalNetworkView(vm,
                                    onOpenActor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) },
                                    onEgo = { n, d -> nav.navigate("actor_network/" + android.net.Uri.encode(n) + "/$d") },
                                    onFullscreen = null)
                            }
                        }
                    }
                    composable("group/{label}") { e ->
                        GroupScreen(vm, e.arguments?.getString("label") ?: "Thema", onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
                            onAsk = { id, t -> ask("group", id, t) })
                    }
                    composable("grouping") {
                        GroupingSettingsScreen(vm, onBack = { nav.popBackStack() })
                    }
                    composable("dossiers") {
                        DossierListScreen(vm, onBack = { nav.popBackStack() }, onOpen = { id -> vm.openDossier(id); nav.navigate("dossier") }, onNew = { nav.navigate("dossier_edit/new") })
                    }
                    composable("dossier") {
                        DossierDetailScreen(
                            vm,
                            onBack = { vm.closeDossier(); nav.popBackStack() },
                            onEdit = { id -> nav.navigate("dossier_edit/$id") },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
                            onAsk = { id, t -> ask("dossier", id, t) },
                        )
                    }
                    composable("dossier_edit/{id}") { e ->
                        val id = e.arguments?.getString("id")?.toLongOrNull()
                        DossierEditScreen(
                            vm,
                            dossierId = id,
                            onBack = { nav.popBackStack() },
                            onSaved = { newId ->
                                if (id == null) { vm.openDossier(newId); nav.navigate("dossier") { popUpTo("dossier_edit/{id}") { inclusive = true } } }
                                else nav.popBackStack()
                            },
                            onDeleted = { vm.closeDossier(); nav.popBackStack("dossiers", inclusive = false) },
                        )
                    }
                    composable("story") { StoryScreen(vm, onBack = { vm.clearAnalyzeState(); nav.popBackStack() }, onAsk = { id, t -> ask("story", id, t) }, onListen = { id -> vm.listen("story", id) }, onCheckClaim = { checkClaim(it) }, onOpenStudy = { nav.navigate("study/$it") }, onOpenActor = { nav.navigate("actor/" + android.net.Uri.encode(it)) }, onCreator = { nav.navigate("creator/story/$it") }) }
                    composable("settings") {
                        SettingsScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onSources = { nav.navigate("sources") },
                            onLlm = { nav.navigate("llm") },
                            onUsage = { nav.navigate("usage") },
                            onGrouping = { nav.navigate("grouping") },
                            onMedia = { nav.navigate("media") },
                            onBriefings = { nav.navigate("briefing_settings") },
                            onSystem = { nav.navigate("system") },
                            onChat = { nav.navigate("chat_settings") },
                        )
                    }
                    composable("topic_new") {
                        TopicNewScreen(vm, onBack = { nav.popBackStack() }, onStarted = { id ->
                            vm.openTopic(id)
                            nav.navigate("topic") { popUpTo("topic_new") { inclusive = true } }
                        })
                    }
                    composable("topic") {
                        TopicDetailScreen(vm, onBack = { vm.closeTopic(); nav.popBackStack() }, onReanalyze = { q, d ->
                            vm.topicDraft = q to d
                            nav.navigate("topic_new")
                        }, onAsk = { id, t -> ask("topic", id, t) }, onCreator = { id -> nav.navigate("creator/topic/$id") })
                    }
                    composable("llm") { LlmSettingsScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("usage") { UsageScreen(vm, onBack = { nav.popBackStack() }, onHistory = { nav.navigate("history") }) }
                    composable("library") {
                        LibraryScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
                            onOpenStudy = { id -> nav.navigate("study/$id") },
                            onOpenProject = { id -> nav.navigate("project/$id") },
                            onOpenVideo = { id -> nav.navigate("creator_out/$id") },
                            onOpenTopic = { id -> vm.openTopic(id); nav.navigate("topic") },
                            onNewTopic = { nav.navigate("topic_new") },
                            onFavoriteFeed = { f -> vm.setFilter(f); nav.popBackStack("feed", inclusive = false) },
                            onTopicSettings = { id -> nav.navigate("topic_settings/$id") },
                        )
                    }
                    composable("topic_settings/{id}") { e ->
                        TopicSettingsScreen(
                            vm,
                            favId = e.arguments?.getString("id")?.toLongOrNull() ?: -1,
                            onBack = { nav.popBackStack() },
                            onFeed = { f -> vm.setFilter(f); nav.popBackStack("feed", inclusive = false) },
                            onAnalyzeNow = { nav.navigate("topic_new") },
                            onOpenTopic = { id -> vm.openTopic(id); nav.navigate("topic") },
                        )
                    }
                    composable("history") {
                        HistoryScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
                            onOpenTopic = { id -> vm.openTopic(id); nav.navigate("topic") },
                        )
                    }
                    composable("sources") { SourcesScreen(vm, onBack = { nav.popBackStack() }, onYoutube = { nav.navigate("youtube_login") }, onLogin = { id -> nav.navigate("source_login/$id") }) }
                    composable("source_login/{id}") { e ->
                        net.jandev.parallax.ui.SourceLoginScreen(vm, e.arguments?.getString("id")?.toIntOrNull() ?: -1, onBack = { nav.popBackStack() })
                    }
                    composable("creator_out/{id}") { e ->
                        net.jandev.parallax.ui.CreatorOutScreen(vm, e.arguments?.getString("id")?.toLongOrNull() ?: -1L, onBack = { nav.popBackStack() })
                    }
                    composable("creator/{kind}/{id}") { e ->
                        net.jandev.parallax.ui.CreatorScreen(vm, e.arguments?.getString("kind") ?: "story", e.arguments?.getString("id")?.toLongOrNull() ?: -1L,
                            onBack = { nav.popBackStack() })
                    }
                    composable("project/{id}") { e ->
                        net.jandev.parallax.ui.ProjectScreen(
                            vm, e.arguments?.getString("id")?.toLongOrNull() ?: -1L,
                            net.jandev.parallax.ui.ProjectNav(
                                story = { id -> vm.openStory(id); nav.navigate("story") },
                                topic = { id -> vm.openTopic(id); nav.navigate("topic") },
                                dossier = { id -> vm.openDossier(id); nav.navigate("dossier") },
                                chat = { id -> vm.openChat(id); nav.navigate("chat") },
                                study = { id -> nav.navigate("study/$id") },
                                actor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) },
                                creator = { id -> nav.navigate("creator/project/$id") },
                            ),
                            onBack = { nav.popBackStack() },
                        )
                    }
                    composable("actor/{name}") { e ->
                        net.jandev.parallax.ui.ActorScreen(
                            vm, android.net.Uri.decode(e.arguments?.getString("name") ?: ""), onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
                            onOpenActor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) },
                            onCheckClaim = { checkClaim(it) },
                            onOpenNetwork = { n, d -> nav.navigate("actor_network/" + android.net.Uri.encode(n) + "/$d") },
                        )
                    }
                    composable("actor_network/{name}/{days}") { e ->
                        net.jandev.parallax.ui.NetworkScreen(
                            vm, android.net.Uri.decode(e.arguments?.getString("name") ?: ""), e.arguments?.getString("days")?.toIntOrNull() ?: 30,
                            onBack = { nav.popBackStack() },
                            onOpenActor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) },
                        )
                    }
                    composable("study/{id}") { e ->
                        net.jandev.parallax.ui.StudyScreen(vm, e.arguments?.getString("id")?.toLongOrNull() ?: -1L, onBack = { nav.popBackStack() })
                    }
                    composable("system") { net.jandev.parallax.ui.SystemScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("media") { net.jandev.parallax.ui.MediaSettingsScreen(vm, onBack = { nav.popBackStack() }, onYoutube = { nav.navigate("youtube_login") }, onQueue = { nav.navigate("transcripts") }) }
                    composable("transcripts") { net.jandev.parallax.ui.TranscriptQueueScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("claim") {
                        net.jandev.parallax.ui.ClaimScreen(vm, claimDraft, onBack = { nav.popBackStack() }, onStarted = {
                            nav.navigate("chat") { popUpTo("claim") { inclusive = true } }
                        })
                    }
                    composable("chats") {
                        net.jandev.parallax.ui.ChatListScreen(
                            vm, onBack = { nav.popBackStack() }, onClaim = { checkClaim("") },
                            onOpen = { id -> vm.openChat(id); nav.navigate("chat") },
                            onNew = { vm.openChat(null); nav.navigate("chat") },
                            onSettings = { nav.navigate("chat_settings") },
                        )
                    }
                    composable("chat") {
                        net.jandev.parallax.ui.ChatScreen(vm, onBack = { nav.popBackStack() }, onInternalLink = { kind, id ->
                            when (kind) {
                                "story" -> { vm.openStory(id); nav.navigate("story") }
                                "topic" -> { vm.openTopic(id); nav.navigate("topic") }
                                "dossier" -> { vm.openDossier(id); nav.navigate("dossier") }
                                "group" -> { vm.openGroup(id); nav.navigate("group/Thema") }
                            }
                        }, onActor = { n -> nav.navigate("actor/" + android.net.Uri.encode(n)) }, onCreator = { id -> nav.navigate("creator/chat/$id") })
                    }
                    composable("chat_settings") { net.jandev.parallax.ui.ChatSettingsScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("youtube_login") { net.jandev.parallax.ui.YoutubeLoginScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("player") {
                        net.jandev.parallax.ui.PlayerScreen(vm, onBack = { nav.popBackStack() }, onOpenStory = { id -> vm.openStory(id); nav.navigate("story") })
                    }
                    composable("briefings") {
                        net.jandev.parallax.ui.BriefingsScreen(vm, onBack = { nav.popBackStack() }, onPlay = { nav.navigate("player") },
                            onSettings = { nav.navigate("briefing_settings") })
                    }
                    composable("briefing_settings") { net.jandev.parallax.ui.BriefingSettingsScreen(vm, onBack = { nav.popBackStack() }) }
                }
                }
                if (showMini) net.jandev.parallax.ui.MiniPlayer(onOpen = { nav.navigate("player") { launchSingleTop = true } })
                }
            }
        }
    }

    companion object {
        const val EXTRA_OPEN = "open"
        const val EXTRA_ID = "id"
    }
}

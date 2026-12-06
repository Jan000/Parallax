package net.jandev.parallax

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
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

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            coil3.compose.setSingletonImageLoaderFactory { ctx -> net.jandev.parallax.ui.parallaxImageLoader(ctx) }
            val showImages by vm.showImages.collectAsState()
            androidx.compose.runtime.LaunchedEffect(showImages) { net.jandev.parallax.ui.ImagePrefs.show = showImages }
            ParallaxTheme {
                val nav = rememberNavController()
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
                        )
                    }
                    composable("group/{label}") { e ->
                        GroupScreen(vm, e.arguments?.getString("label") ?: "Thema", onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") })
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
                    composable("story") { StoryScreen(vm, onBack = { vm.clearAnalyzeState(); nav.popBackStack() }) }
                    composable("settings") {
                        SettingsScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onSources = { nav.navigate("sources") },
                            onLlm = { nav.navigate("llm") },
                            onUsage = { nav.navigate("usage") },
                            onGrouping = { nav.navigate("grouping") },
                            onMedia = { nav.navigate("media") },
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
                        })
                    }
                    composable("llm") { LlmSettingsScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("usage") { UsageScreen(vm, onBack = { nav.popBackStack() }, onHistory = { nav.navigate("history") }) }
                    composable("library") {
                        LibraryScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onOpenStory = { id -> vm.openStory(id); nav.navigate("story") },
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
                    composable("sources") { SourcesScreen(vm, onBack = { nav.popBackStack() }, onYoutube = { nav.navigate("youtube_login") }) }
                    composable("media") { net.jandev.parallax.ui.MediaSettingsScreen(vm, onBack = { nav.popBackStack() }, onYoutube = { nav.navigate("youtube_login") }) }
                    composable("youtube_login") { net.jandev.parallax.ui.YoutubeLoginScreen(vm, onBack = { nav.popBackStack() }) }
                }
            }
        }
    }
}

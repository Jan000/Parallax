package net.jandev.parallax

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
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
import net.jandev.parallax.ui.TopicsScreen

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            ParallaxTheme {
                val nav = rememberNavController()
                NavHost(nav, startDestination = "feed") {
                    composable("feed") {
                        FeedScreen(
                            vm,
                            onOpen = { id -> vm.openStory(id); nav.navigate("story") },
                            onSettings = { nav.navigate("settings") },
                            onTopics = { nav.navigate("topics") },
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
                        )
                    }
                    composable("topics") {
                        TopicsScreen(
                            vm,
                            onBack = { nav.popBackStack() },
                            onNew = { nav.navigate("topic_new") },
                            onOpen = { id -> vm.openTopic(id); nav.navigate("topic") },
                        )
                    }
                    composable("topic_new") {
                        TopicNewScreen(vm, onBack = { nav.popBackStack() }, onStarted = { id ->
                            vm.openTopic(id)
                            nav.navigate("topic") { popUpTo("topics") }
                        })
                    }
                    composable("topic") { TopicDetailScreen(vm, onBack = { vm.closeTopic(); nav.popBackStack() }) }
                    composable("llm") { LlmSettingsScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("usage") { UsageScreen(vm, onBack = { nav.popBackStack() }) }
                    composable("sources") { SourcesScreen(vm, onBack = { nav.popBackStack() }) }
                }
            }
        }
    }
}

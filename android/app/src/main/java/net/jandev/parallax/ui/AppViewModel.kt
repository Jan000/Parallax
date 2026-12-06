package net.jandev.parallax.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import net.jandev.parallax.data.Api
import net.jandev.parallax.data.AnalyzeResult
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.LlmSettings
import net.jandev.parallax.data.ModelInfo
import net.jandev.parallax.data.Prefs
import net.jandev.parallax.data.ServerConfig
import net.jandev.parallax.data.Source
import net.jandev.parallax.data.StoryCard
import net.jandev.parallax.data.StoryDetail
import net.jandev.parallax.data.Usage

data class FeedState(
    val filter: String = "all",
    val query: String = "",
    val items: List<StoryCard> = emptyList(),
    val cursor: String? = null,
    val loading: Boolean = false,
    val endReached: Boolean = false,
    val error: String? = null,
)

sealed interface Load<out T> {
    data object Loading : Load<Nothing>
    data class Ok<T>(val value: T) : Load<T>
    data class Err(val message: String) : Load<Nothing>
}

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = Prefs(app)
    private var api: Api? = null

    private val _server = MutableStateFlow<ServerConfig?>(null)
    val server: StateFlow<ServerConfig?> = _server.asStateFlow()

    private val _bubbles = MutableStateFlow<List<Bubble>>(emptyList())
    val bubbles: StateFlow<List<Bubble>> = _bubbles.asStateFlow()

    private val _feed = MutableStateFlow(FeedState())
    val feed: StateFlow<FeedState> = _feed.asStateFlow()

    private val _story = MutableStateFlow<Load<StoryDetail>>(Load.Loading)
    val story: StateFlow<Load<StoryDetail>> = _story.asStateFlow()

    private val _sources = MutableStateFlow<Load<List<Source>>>(Load.Loading)
    val sources: StateFlow<Load<List<Source>>> = _sources.asStateFlow()

    init {
        viewModelScope.launch {
            prefs.server.distinctUntilChanged().collect { cfg ->
                _server.value = cfg
                api = if (cfg.isComplete) Api(cfg.url, cfg.token) else null
                if (api != null) {
                    loadBubbles()
                    refresh()
                }
            }
        }
    }

    fun saveServer(cfg: ServerConfig) = viewModelScope.launch { prefs.save(cfg) }

    suspend fun testServer(cfg: ServerConfig): String = runCatching {
        val a = Api(cfg.url, cfg.token)
        if (!a.health()) return "Server nicht erreichbar"
        a.bubbles()
        "Verbindung ok"
    }.getOrElse { "Fehler: ${it.message}" }

    private suspend fun loadBubbles() {
        runCatching { api?.bubbles() }.getOrNull()?.let { _bubbles.value = it }
    }

    fun setFilter(filter: String) {
        if (filter == _feed.value.filter) return
        _feed.update { FeedState(filter = filter, query = it.query) }
        refresh()
    }

    fun setQuery(q: String) {
        _feed.update { it.copy(query = q) }
    }

    fun refresh() {
        _feed.update { it.copy(items = emptyList(), cursor = null, endReached = false, error = null) }
        loadMore()
    }

    fun loadMore() {
        val st = _feed.value
        val a = api ?: return
        if (st.loading || st.endReached) return
        _feed.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            runCatching { a.stories(st.filter, st.cursor, st.query) }
                .onSuccess { page ->
                    _feed.update {
                        it.copy(
                            items = (it.items + page.items).distinctBy { s -> s.id },
                            cursor = page.nextCursor,
                            endReached = page.nextCursor == null,
                            loading = false,
                        )
                    }
                }
                .onFailure { e -> _feed.update { it.copy(loading = false, error = e.message ?: "Fehler") } }
        }
    }

    fun openStory(id: Long) {
        _story.value = Load.Loading
        val a = api ?: return
        viewModelScope.launch {
            _story.value = runCatching { Load.Ok(a.story(id)) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    fun loadSources() {
        val a = api ?: return
        viewModelScope.launch {
            _sources.value = runCatching { Load.Ok(a.sources()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    fun toggleSource(src: Source) {
        val a = api ?: return
        viewModelScope.launch {
            runCatching { a.setSourceActive(src.id, !src.active) }.onSuccess { upd ->
                val cur = (_sources.value as? Load.Ok)?.value ?: return@onSuccess
                _sources.value = Load.Ok(cur.map { if (it.id == upd.id) upd else it })
            }
        }
    }

    // ---------- LLM & Budget ----------
    private val _llm = MutableStateFlow<Load<Pair<LlmSettings, List<ModelInfo>>>>(Load.Loading)
    val llm: StateFlow<Load<Pair<LlmSettings, List<ModelInfo>>>> = _llm.asStateFlow()

    private val _usage = MutableStateFlow<Load<Usage>>(Load.Loading)
    val usage: StateFlow<Load<Usage>> = _usage.asStateFlow()

    private val _analyzing = MutableStateFlow<AnalyzeResult?>(null)
    val analyzing: StateFlow<AnalyzeResult?> = _analyzing.asStateFlow()

    fun loadLlm() {
        val a = api ?: return
        viewModelScope.launch {
            _llm.value = runCatching { Load.Ok(a.llmSettings() to a.models()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveLlm(cfg: LlmSettings): String {
        val a = api ?: return "Kein Server"
        return runCatching {
            val saved = a.saveLlmSettings(cfg)
            val models = (_llm.value as? Load.Ok)?.value?.second ?: a.models()
            _llm.value = Load.Ok(saved to models)
            "Gespeichert"
        }.getOrElse { "Fehler: ${it.message}" }
    }

    fun loadUsage() {
        val a = api ?: return
        viewModelScope.launch {
            _usage.value = runCatching { Load.Ok(a.usage()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    fun analyzeStory(id: Long) {
        val a = api ?: return
        _analyzing.value = AnalyzeResult(status = "running")
        viewModelScope.launch {
            val res = runCatching { a.analyze(id) }.getOrElse { AnalyzeResult(status = "error", detail = it.message) }
            _analyzing.value = res
            if (res.status == "ok") {
                _story.value = runCatching { Load.Ok(a.story(id)) }.getOrElse { _story.value }
                refresh()
            }
        }
    }

    fun clearAnalyzeState() {
        _analyzing.value = null
    }
}

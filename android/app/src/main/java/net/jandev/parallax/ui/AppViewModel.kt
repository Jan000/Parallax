package net.jandev.parallax.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import net.jandev.parallax.data.Api
import net.jandev.parallax.data.AnalyzeResult
import net.jandev.parallax.data.Bubble
import net.jandev.parallax.data.LlmSettings
import net.jandev.parallax.data.ModelInfo
import net.jandev.parallax.data.Prefs
import net.jandev.parallax.data.ServerConfig
import net.jandev.parallax.data.Source
import net.jandev.parallax.data.AnalysisItem
import net.jandev.parallax.data.AutoStatus
import net.jandev.parallax.data.Favorite
import net.jandev.parallax.data.FavoriteIn
import net.jandev.parallax.data.StoryCard
import net.jandev.parallax.data.StoryDetail
import net.jandev.parallax.data.UsageItem
import net.jandev.parallax.data.UsageTotals
import net.jandev.parallax.data.StoryPreview
import net.jandev.parallax.data.Suggestion
import net.jandev.parallax.data.TopicCreateRequest
import net.jandev.parallax.data.TopicDepth
import net.jandev.parallax.data.TopicDetail
import net.jandev.parallax.data.TopicPreview
import net.jandev.parallax.data.TopicRequest
import net.jandev.parallax.data.TopicSummary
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
                    refreshCreditBanner()
                    loadFavorites()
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
        refreshCreditBanner()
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

    private val _autoStatus = MutableStateFlow<AutoStatus?>(null)
    val autoStatus: StateFlow<AutoStatus?> = _autoStatus.asStateFlow()

    fun loadAutoStatus() {
        val a = api ?: return
        viewModelScope.launch { runCatching { a.autoStatus() }.onSuccess { _autoStatus.value = it } }
    }

    fun loadLlm() {
        loadAutoStatus()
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
            loadAutoStatus()
            "Gespeichert"
        }.getOrElse { "Fehler: ${it.message}" }
    }

    fun loadUsage() {
        val a = api ?: return
        viewModelScope.launch {
            _usage.value = runCatching { Load.Ok(a.usage()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    private val _storyPreview = MutableStateFlow<Load<StoryPreview>?>(null)
    val storyPreview: StateFlow<Load<StoryPreview>?> = _storyPreview.asStateFlow()

    /** Kostenangebot je Modell für die Analyse der aktuellen Story laden (kostenlos). */
    fun loadStoryPreview(id: Long) {
        val a = api ?: return
        _storyPreview.value = Load.Loading
        viewModelScope.launch {
            _storyPreview.value = runCatching { Load.Ok(a.storyPreview(id)) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    // ---------- Export / Gedankengang ----------
    suspend fun exportPdf(path: String): Pair<String, ByteArray> = (api ?: error("Kein Server")).downloadPdf(path)

    /** Gespeicherten Gedankengang übersetzen lassen (Haiku, < 1 Cent) und in Story/Themen-Ansicht übernehmen. */
    suspend fun translateThinking(kind: String, id: Long): Result<String> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return runCatching { a.translateThinking(kind, id).thinkingDe }.onSuccess { de ->
            if (kind == "story") (_story.value as? Load.Ok)?.let { st ->
                st.value.analysis?.takeIf { it.id == id }?.let { _story.value = Load.Ok(st.value.copy(analysis = it.copy(thinkingDe = de))) }
            } else (_topic.value as? Load.Ok)?.let { t -> if (t.value.id == id) _topic.value = Load.Ok(t.value.copy(thinkingDe = de)) }
            refreshCreditBanner()
        }
    }

    // ---------- Live-Fortschritt ----------
    private val _progress = MutableStateFlow<net.jandev.parallax.data.LlmProgress?>(null)
    val progress: StateFlow<net.jandev.parallax.data.LlmProgress?> = _progress.asStateFlow()
    private var progressJob: kotlinx.coroutines.Job? = null

    /** Fortschritt eines Aufrufs abfragen, solange [active] true liefert; nur Einträge ab [since] (ältere Läufe ausblenden). */
    private fun pollProgress(purpose: String, refId: Long, since: java.time.Instant?, intervalMs: Long = 1000, active: () -> Boolean) {
        val a = api ?: return
        progressJob?.cancel()
        _progress.value = null
        progressJob = viewModelScope.launch {
            while (true) {
                runCatching { a.progress(purpose, refId) }.getOrNull()?.let { p ->
                    val started = runCatching { java.time.OffsetDateTime.parse(p.startedAt).toInstant() }.getOrNull()
                    if (since == null || (started != null && started >= since.minusSeconds(5))) _progress.value = p
                }
                if (!active()) break
                delay(intervalMs)
            }
        }
    }

    fun analyzeStory(id: Long, model: String, overrideBudget: Boolean) {
        val a = api ?: return
        _analyzing.value = AnalyzeResult(status = "running", model = model)
        pollProgress("story_analysis", id, java.time.Instant.now()) { _analyzing.value?.status == "running" }
        viewModelScope.launch {
            val res = runCatching { a.analyze(id, model, overrideBudget) }.getOrElse { AnalyzeResult(status = "error", detail = it.message) }
            _analyzing.value = res
            if (res.status == "ok") {
                _storyPreview.value = null
                _story.value = runCatching { Load.Ok(a.story(id)) }.getOrElse { _story.value }
                refresh()
                refreshCreditBanner()
            }
        }
    }

    fun clearAnalyzeState() {
        _analyzing.value = null
        _storyPreview.value = null
        progressJob?.cancel()
        _progress.value = null
    }

    // ---------- Guthaben-Warnung ----------
    private val _creditWarning = MutableStateFlow<String?>(null)
    val creditWarning: StateFlow<String?> = _creditWarning.asStateFlow()

    /** Restguthaben für die Kopfzeile (null = nicht eingetragen), dazu ob es unter der Warnschwelle liegt. */
    private val _credit = MutableStateFlow<Pair<Double, Boolean>?>(null)
    val credit: StateFlow<Pair<Double, Boolean>?> = _credit.asStateFlow()

    fun refreshCreditBanner() {
        val a = api ?: return
        viewModelScope.launch {
            val cfg = runCatching { a.llmSettings() }.getOrNull() ?: return@launch
            _credit.value = cfg.creditRemainingUsd?.let { it to (cfg.creditLow || cfg.creditExhausted) }
            _creditWarning.value = when {
                cfg.creditExhausted -> "Anthropic-Guthaben aufgebraucht – LLM-Analysen pausieren."
                cfg.creditLow && cfg.creditRemainingUsd != null ->
                    "Anthropic-Guthaben niedrig: noch ${usd(cfg.creditRemainingUsd)} (Warnung unter ${usd(cfg.creditWarnUsd)})."
                else -> null
            }
        }
    }

    // ---------- Themen-Analysen ----------
    /** Vorbelegung (Thema, Tage) für die nächste neue Themen-Analyse, z. B. aus einem Favoriten. */
    var topicDraft: Pair<String, Int>? = null

    // ---------- Bibliothek ----------
    private val _favorites = MutableStateFlow<List<Favorite>>(emptyList())
    val favorites: StateFlow<List<Favorite>> = _favorites.asStateFlow()

    fun loadFavorites() {
        val a = api ?: return
        viewModelScope.launch { runCatching { a.favorites() }.onSuccess { _favorites.value = it } }
    }

    fun isFavorite(query: String): Favorite? = _favorites.value.firstOrNull { it.query.equals(query.trim(), ignoreCase = true) }

    /** Thema als Favorit an-/abwählen. */
    fun toggleFavorite(query: String, label: String? = null, days: Int = 7) {
        val a = api ?: return
        val q = query.trim()
        if (q.length < 2) return
        viewModelScope.launch {
            runCatching {
                val existing = isFavorite(q)
                if (existing != null) a.deleteFavorite(existing.id) else a.addFavorite(FavoriteIn(q, label, days))
                _favorites.value = a.favorites()
            }
        }
    }

    suspend fun updateFavorite(id: Long, u: net.jandev.parallax.data.FavoriteUpdate): Result<Favorite> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return runCatching { a.updateFavorite(id, u) }.onSuccess { runCatching { _favorites.value = a.favorites() } }
    }

    fun deleteFavorite(id: Long) {
        val a = api ?: return
        viewModelScope.launch { runCatching { a.deleteFavorite(id); _favorites.value = a.favorites() } }
    }

    /** Story merken / vergessen; aktualisiert Detail, Feed und Liste der gespeicherten Storys. */
    fun toggleSaved(id: Long, saved: Boolean) {
        val a = api ?: return
        viewModelScope.launch {
            runCatching { if (saved) a.unsaveStory(id) else a.saveStory(id) }.onSuccess {
                (_story.value as? Load.Ok)?.let { if (it.value.id == id) _story.value = Load.Ok(it.value.copy(isSaved = !saved)) }
                _feed.update { f -> f.copy(items = f.items.map { if (it.id == id) it.copy(isSaved = !saved) else it }) }
                loadSaved()
            }
        }
    }

    private val _saved = MutableStateFlow<Load<List<StoryCard>>>(Load.Loading)
    val saved: StateFlow<Load<List<StoryCard>>> = _saved.asStateFlow()

    fun loadSaved() {
        val a = api ?: return
        viewModelScope.launch {
            _saved.value = runCatching { Load.Ok(a.stories("saved").items) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    data class ListState<T>(val items: List<T> = emptyList(), val loading: Boolean = false, val end: Boolean = false, val error: String? = null)

    private val _analyses = MutableStateFlow(ListState<AnalysisItem>())
    val analyses: StateFlow<ListState<AnalysisItem>> = _analyses.asStateFlow()
    private var analysesKind = "all"
    private var analysesNext: String? = null

    fun loadAnalyses(kind: String = analysesKind, more: Boolean = false) {
        val a = api ?: return
        if (more && (_analyses.value.end || _analyses.value.loading)) return
        if (!more) { analysesKind = kind; analysesNext = null; _analyses.value = ListState(loading = true) }
        else _analyses.update { it.copy(loading = true) }
        viewModelScope.launch {
            runCatching { a.analyses(analysesKind, if (more) analysesNext else null) }
                .onSuccess { p -> analysesNext = p.nextBefore; _analyses.update { it.copy(items = it.items + p.items, loading = false, end = p.nextBefore == null) } }
                .onFailure { e -> _analyses.update { it.copy(loading = false, error = e.message) } }
        }
    }

    private val _history = MutableStateFlow(ListState<UsageItem>())
    val history: StateFlow<ListState<UsageItem>> = _history.asStateFlow()
    private val _historyTotals = MutableStateFlow<UsageTotals?>(null)
    val historyTotals: StateFlow<UsageTotals?> = _historyTotals.asStateFlow()
    private var historyPaidOnly = true
    private var historyNext: Long? = null

    fun loadHistory(paidOnly: Boolean = historyPaidOnly, more: Boolean = false) {
        val a = api ?: return
        if (more && (_history.value.end || _history.value.loading)) return
        if (!more) { historyPaidOnly = paidOnly; historyNext = null; _history.value = ListState(loading = true) }
        else _history.update { it.copy(loading = true) }
        viewModelScope.launch {
            runCatching { a.usageHistory(historyPaidOnly, if (more) historyNext else null) }
                .onSuccess { h ->
                    historyNext = h.nextBeforeId
                    _historyTotals.value = h.totals
                    _history.update { it.copy(items = it.items + h.items, loading = false, end = h.nextBeforeId == null) }
                }
                .onFailure { e -> _history.update { it.copy(loading = false, error = e.message) } }
        }
    }

    private val _topics = MutableStateFlow<Load<List<TopicSummary>>>(Load.Loading)
    val topics: StateFlow<Load<List<TopicSummary>>> = _topics.asStateFlow()

    private val _depths = MutableStateFlow<List<TopicDepth>>(emptyList())
    val depths: StateFlow<List<TopicDepth>> = _depths.asStateFlow()

    private val _topic = MutableStateFlow<Load<TopicDetail>>(Load.Loading)
    val topic: StateFlow<Load<TopicDetail>> = _topic.asStateFlow()
    private var topicPoll: Job? = null

    fun loadTopics() {
        val a = api ?: return
        viewModelScope.launch {
            _topics.value = runCatching { Load.Ok(a.topics()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
            if (_depths.value.isEmpty()) runCatching { a.topicDepths() }.onSuccess { _depths.value = it }
            if ((_llm.value as? Load.Ok) == null) loadLlm()
        }
    }

    suspend fun previewTopic(r: TopicRequest): Result<TopicPreview> =
        api?.let { a -> runCatching { a.topicPreview(r) } } ?: Result.failure(IllegalStateException("Kein Server"))

    private val _suggestions = MutableStateFlow<List<Suggestion>>(emptyList())
    val suggestions: StateFlow<List<Suggestion>> = _suggestions.asStateFlow()

    fun loadSuggestions() {
        val a = api ?: return
        viewModelScope.launch { runCatching { a.suggestions() }.onSuccess { _suggestions.value = it } }
    }

    suspend fun startTopic(r: TopicCreateRequest): Result<Long> =
        api?.let { a -> runCatching { a.createTopic(r).id } } ?: Result.failure(IllegalStateException("Kein Server"))

    /** Lädt eine Themen-Analyse und fragt alle 5 s nach, solange sie läuft. */
    fun openTopic(id: Long) {
        val a = api ?: return
        topicPoll?.cancel()
        _topic.value = Load.Loading
        topicPoll = viewModelScope.launch {
            while (true) {
                val res = runCatching { a.topic(id) }
                _topic.value = res.fold({ Load.Ok(it) }, { Load.Err(it.message ?: "Fehler") })
                val st = res.getOrNull()?.status
                if (st in setOf("queued", "running") && progressJob?.isActive != true) {
                    val created = res.getOrNull()?.createdAt?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() }
                    pollProgress("topic_analysis", id, created, 1000) {
                        ((_topic.value as? Load.Ok)?.value?.status ?: "running") in setOf("queued", "running")
                    }
                }
                if (st == null || st !in setOf("queued", "running")) break
                delay(5000)
            }
            refreshCreditBanner()
        }
    }

    fun closeTopic() {
        topicPoll?.cancel()
        progressJob?.cancel()
        _progress.value = null
        loadTopics()
    }
}

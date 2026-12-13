package net.jandev.parallax.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import net.jandev.parallax.data.Api
import net.jandev.parallax.data.AnalyzeResult
import net.jandev.parallax.data.Bubble
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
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

/**
 * Wie `runCatching`, gibt Abbrüche aber weiter: Verlässt ein Bildschirm die Komposition oder startet ein
 * Effekt mit neuem Schlüssel neu, darf der Abbruch nicht als Fehler („coroutine was canceled …“) angezeigt werden.
 */
private inline fun <R> attempt(block: () -> R): Result<R> =
    try { Result.success(block()) } catch (e: kotlinx.coroutines.CancellationException) { throw e } catch (e: Throwable) { Result.failure(e) }

class AppViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = Prefs(app)
    private var api: Api? = null

    private val _server = MutableStateFlow<ServerConfig?>(null)
    val server: StateFlow<ServerConfig?> = _server.asStateFlow()

    private val _bubbles = MutableStateFlow<List<Bubble>>(emptyList())
    val bubbles: StateFlow<List<Bubble>> = _bubbles.asStateFlow()

    // Bubbles ändern sich selten: zuletzt geladene Liste zwischenspeichern, damit Leisten/Farben auch dann erscheinen,
    // wenn der erste Abruf beim Start scheitert (z. B. Tailscale noch nicht verbunden).
    private val bubbleCache = app.getSharedPreferences("bubbles", android.content.Context.MODE_PRIVATE)

    init {
        bubbleCache.getString("list", null)?.let { cached ->
            runCatching { net.jandev.parallax.data.ApiJson.decodeFromString<List<Bubble>>(cached) }.getOrNull()?.let { _bubbles.value = it }
        }
    }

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
                net.jandev.parallax.data.ServerAuth.base = cfg.url
                net.jandev.parallax.data.ServerAuth.token = cfg.token
                if (api != null) {
                    loadBubbles()
                    loadOverview()
                    refresh()
                    refreshCreditBanner()
                    loadFavorites()
                }
            }
        }
    }

    fun saveServer(cfg: ServerConfig) = viewModelScope.launch { prefs.save(cfg) }

    suspend fun testServer(cfg: ServerConfig): String = attempt {
        val a = Api(cfg.url, cfg.token)
        if (!a.health()) return "Server nicht erreichbar"
        a.bubbles()
        "Verbindung ok"
    }.getOrElse { "Fehler: ${it.message}" }

    private var bubblesFresh = false

    private suspend fun loadBubbles() {
        attempt { api?.bubbles() }.getOrNull()?.takeIf { it.isNotEmpty() }?.let {
            _bubbles.value = it
            bubblesFresh = true
            bubbleCache.edit().putString("list", net.jandev.parallax.data.ApiJson.encodeToString(it)).apply()
        }
    }

    /** Bubble-Liste erneut holen, solange seit dem Start noch kein Abruf geklappt hat. */
    private fun ensureBubbles() {
        if (!bubblesFresh) viewModelScope.launch { loadBubbles() }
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
        ensureBubbles()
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
            // „Alle“ ohne Suche: nur Storys ab 3 Quellen (Einzel-/Zweiermeldungen stehen im Überblick bei ihren Themen)
            val minSources = if (st.filter == "all" && st.query.isBlank()) ALL_MIN_SOURCES else null
            attempt { a.stories(st.filter, st.cursor, st.query, minSources) }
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
            _story.value = attempt { Load.Ok(a.story(id)) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    fun loadSources() {
        val a = api ?: return
        viewModelScope.launch {
            _sources.value = attempt { Load.Ok(a.sources()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    fun toggleSource(src: Source) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.setSourceActive(src.id, !src.active) }.onSuccess { upd ->
                val cur = (_sources.value as? Load.Ok)?.value ?: return@onSuccess
                _sources.value = Load.Ok(cur.map { if (it.id == upd.id) upd else it })
            }
        }
    }

    fun updateSource(src: Source, p: net.jandev.parallax.data.SourcePatch) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.patchSource(src.id, p) }.onSuccess { upd ->
                val cur = (_sources.value as? Load.Ok)?.value ?: return@onSuccess
                _sources.value = Load.Ok(cur.map { if (it.id == upd.id) upd else it })
            }
        }
    }

    fun deleteSource(src: Source) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.deleteSource(src.id) }.onSuccess {
                val cur = (_sources.value as? Load.Ok)?.value ?: return@onSuccess
                _sources.value = Load.Ok(cur.filter { it.id != src.id })
            }
        }
    }

    suspend fun discoverSource(url: String): Result<net.jandev.parallax.data.SourceDiscovery> =
        attempt { api!!.discoverSource(url) }

    suspend fun addSource(r: net.jandev.parallax.data.AddSourceRequest): Result<Source> =
        attempt { api!!.addSource(r) }.onSuccess { loadSources() }

    // ---------- Medien & YouTube ----------
    private val _media = MutableStateFlow<Load<net.jandev.parallax.data.MediaSettings>>(Load.Loading)
    val media: StateFlow<Load<net.jandev.parallax.data.MediaSettings>> = _media.asStateFlow()

    fun loadMedia() {
        val a = api ?: return
        viewModelScope.launch { _media.value = attempt { Load.Ok(a.mediaSettings()) }.getOrElse { Load.Err(it.message ?: "Fehler") } }
    }

    fun saveMedia(u: net.jandev.parallax.data.MediaSettingsUpdate) {
        val a = api ?: return
        viewModelScope.launch { attempt { a.saveMediaSettings(u) }.onSuccess { _media.value = Load.Ok(it) } }
    }

    val showImages: StateFlow<Boolean> = prefs.showImages.stateIn(viewModelScope, kotlinx.coroutines.flow.SharingStarted.Eagerly, true)
    fun setShowImages(v: Boolean) = viewModelScope.launch { prefs.setShowImages(v) }

    suspend fun articleText(id: Long): Result<net.jandev.parallax.data.ArticleText> = attempt { api!!.articleText(id) }

    suspend fun uploadYoutubeCookies(txt: String): Result<net.jandev.parallax.data.CookieResult> =
        attempt { api!!.uploadYoutubeCookies(txt) }.also { loadMedia() }

    fun deleteYoutubeCookies() {
        val a = api ?: return
        viewModelScope.launch { attempt { a.deleteYoutubeCookies() }; loadMedia() }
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
        viewModelScope.launch { attempt { a.autoStatus() }.onSuccess { _autoStatus.value = it } }
    }

    fun loadLlm() {
        loadAutoStatus()
        val a = api ?: return
        viewModelScope.launch {
            _llm.value = attempt { Load.Ok(a.llmSettings() to a.models()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveLlm(cfg: LlmSettings): String {
        val a = api ?: return "Kein Server"
        return attempt {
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
            _usage.value = attempt { Load.Ok(a.usage()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
        }
    }

    private val _storyPreview = MutableStateFlow<Load<StoryPreview>?>(null)
    val storyPreview: StateFlow<Load<StoryPreview>?> = _storyPreview.asStateFlow()

    /** Kostenangebot je Modell für die Analyse der aktuellen Story laden (kostenlos). */
    private val _previewRefreshing = MutableStateFlow(false)
    val previewRefreshing: StateFlow<Boolean> = _previewRefreshing.asStateFlow()

    /** Kostenangebot laden; bei geänderter Artikelzahl bleibt das alte Angebot sichtbar, bis das neue da ist. */
    fun loadStoryPreview(id: Long, maxArticles: Int? = null) {
        val a = api ?: return
        if (_storyPreview.value is Load.Ok) _previewRefreshing.value = true else _storyPreview.value = Load.Loading
        viewModelScope.launch {
            _storyPreview.value = attempt { Load.Ok(a.storyPreview(id, maxArticles)) }.getOrElse { Load.Err(it.message ?: "Fehler") }
            _previewRefreshing.value = false
        }
    }

    // ---------- Export / Gedankengang ----------
    suspend fun exportPdf(path: String): Pair<String, ByteArray> = (api ?: error("Kein Server")).downloadPdf(path)

    /** Gespeicherten Gedankengang übersetzen lassen (Haiku, < 1 Cent) und in Story/Themen-Ansicht übernehmen. */
    suspend fun translateThinking(kind: String, id: Long): Result<String> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.translateThinking(kind, id).thinkingDe }.onSuccess { de ->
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
                attempt { a.progress(purpose, refId) }.getOrNull()?.let { p ->
                    val started = attempt { java.time.OffsetDateTime.parse(p.startedAt).toInstant() }.getOrNull()
                    if (since == null || (started != null && started >= since.minusSeconds(5))) _progress.value = p
                }
                if (!active()) break
                delay(intervalMs)
            }
        }
    }

    fun analyzeStory(id: Long, model: String, overrideBudget: Boolean, maxArticles: Int? = null) {
        val a = api ?: return
        _analyzing.value = AnalyzeResult(status = "running", model = model)
        pollProgress("story_analysis", id, java.time.Instant.now()) { _analyzing.value?.status == "running" }
        viewModelScope.launch {
            val res = attempt { a.analyze(id, model, overrideBudget, maxArticles) }.getOrElse { AnalyzeResult(status = "error", detail = it.message) }
            _analyzing.value = res
            if (res.status == "ok") {
                _storyPreview.value = null
                _story.value = attempt { Load.Ok(a.story(id)) }.getOrElse { _story.value }
                refresh()
                refreshCreditBanner()
                awaitVerification("story", id)  // Belegprüfung läuft automatisch im Hintergrund
            }
        }
    }

    // ---------- Belegprüfung ----------
    suspend fun verifyStats(days: Int) = attempt { req().verifyStats(days) }
    suspend fun transcriptQueue() = attempt { req().transcriptQueue() }

    private val _verifying = MutableStateFlow<String?>(null)  // "story:<id>" bzw. "topic:<id>" während der Prüfung
    val verifying: StateFlow<String?> = _verifying.asStateFlow()
    private var verifyJob: kotlinx.coroutines.Job? = null

    /** Prüfung anstoßen (für ältere Analysen) und auf das Ergebnis warten. */
    fun verify(kind: String, ownerId: Long, analysisId: Long, overrideBudget: Boolean = false) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.verify(kind, analysisId, overrideBudget) }.onSuccess { awaitVerification(kind, ownerId) }
        }
    }

    /** Lädt Story/Thema alle 5 s neu, bis eine (neue) Belegprüfung vorliegt (höchstens 3 Minuten). */
    private fun awaitVerification(kind: String, ownerId: Long) {
        val a = api ?: return
        verifyJob?.cancel()
        _verifying.value = "$kind:$ownerId"
        verifyJob = viewModelScope.launch {
            val before = currentCheck(kind)
            repeat(36) {
                delay(5000)
                if (kind == "story") attempt { a.story(ownerId) }.onSuccess { d -> if ((_story.value as? Load.Ok)?.value?.id == ownerId) _story.value = Load.Ok(d) }
                else attempt { a.topic(ownerId) }.onSuccess { d -> if ((_topic.value as? Load.Ok)?.value?.id == ownerId) _topic.value = Load.Ok(d) }
                val now = currentCheck(kind)
                if (now != null && now != before) { _verifying.value = null; return@launch }
            }
            _verifying.value = null
        }
    }

    private fun currentCheck(kind: String): String? =
        if (kind == "story") (_story.value as? Load.Ok)?.value?.analysis?.verification?.checkedAt
        else (_topic.value as? Load.Ok)?.value?.verification?.checkedAt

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
            val cfg = attempt { a.llmSettings() }.getOrNull() ?: return@launch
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
        viewModelScope.launch { attempt { a.favorites() }.onSuccess { _favorites.value = it } }
    }

    fun isFavorite(query: String): Favorite? = _favorites.value.firstOrNull { it.query.equals(query.trim(), ignoreCase = true) }

    /** Thema als Favorit an-/abwählen. */
    fun toggleFavorite(query: String, label: String? = null, days: Int = 7) {
        val a = api ?: return
        val q = query.trim()
        if (q.length < 2) return
        viewModelScope.launch {
            attempt {
                val existing = isFavorite(q)
                if (existing != null) a.deleteFavorite(existing.id) else a.addFavorite(FavoriteIn(q, label, days))
                _favorites.value = a.favorites()
            }
        }
    }

    suspend fun updateFavorite(id: Long, u: net.jandev.parallax.data.FavoriteUpdate): Result<Favorite> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.updateFavorite(id, u) }.onSuccess { attempt { _favorites.value = a.favorites() } }
    }

    fun deleteFavorite(id: Long) {
        val a = api ?: return
        viewModelScope.launch { attempt { a.deleteFavorite(id); _favorites.value = a.favorites() } }
    }

    /** Story merken / vergessen; aktualisiert Detail, Feed und Liste der gespeicherten Storys. */
    fun toggleSaved(id: Long, saved: Boolean) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { if (saved) a.unsaveStory(id) else a.saveStory(id) }.onSuccess {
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
            _saved.value = attempt { Load.Ok(a.stories("saved").items) }.getOrElse { Load.Err(it.message ?: "Fehler") }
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
            attempt { a.analyses(analysesKind, if (more) analysesNext else null) }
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
            attempt { a.usageHistory(historyPaidOnly, if (more) historyNext else null) }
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
            _topics.value = attempt { Load.Ok(a.topics()) }.getOrElse { Load.Err(it.message ?: "Fehler") }
            if (_depths.value.isEmpty()) attempt { a.topicDepths() }.onSuccess { _depths.value = it }
            if ((_llm.value as? Load.Ok) == null) loadLlm()
        }
    }

    suspend fun previewTopic(r: TopicRequest): Result<TopicPreview> =
        api?.let { a -> attempt { a.topicPreview(r) } } ?: Result.failure(IllegalStateException("Kein Server"))

    private val _suggestions = MutableStateFlow<List<Suggestion>>(emptyList())
    val suggestions: StateFlow<List<Suggestion>> = _suggestions.asStateFlow()

    fun loadSuggestions() {
        val a = api ?: return
        viewModelScope.launch { attempt { a.suggestions() }.onSuccess { _suggestions.value = it } }
    }

    suspend fun startTopic(r: TopicCreateRequest): Result<Long> =
        api?.let { a -> attempt { a.createTopic(r).id } } ?: Result.failure(IllegalStateException("Kein Server"))

    /** Wegen Budget nicht gestartete Themen-Analyse mit denselben Einstellungen bewusst über das Budget neu starten. */
    fun retryTopicOverBudget(t: net.jandev.parallax.data.TopicDetail) {
        viewModelScope.launch {
            startTopic(TopicCreateRequest(t.query, t.days, t.depth, t.model, overrideBudget = true))
                .onSuccess { openTopic(it) }
                .onFailure { e -> _topic.value = Load.Err(e.message ?: "Fehler") }
        }
    }

    /** Lädt eine Themen-Analyse und fragt alle 5 s nach, solange sie läuft. */
    fun openTopic(id: Long) {
        val a = api ?: return
        topicPoll?.cancel()
        _topic.value = Load.Loading
        topicPoll = viewModelScope.launch {
            while (true) {
                val res = attempt { a.topic(id) }
                _topic.value = res.fold({ Load.Ok(it) }, { Load.Err(it.message ?: "Fehler") })
                val st = res.getOrNull()?.status
                if (st in setOf("queued", "running") && progressJob?.isActive != true) {
                    val created = res.getOrNull()?.createdAt?.let { attempt { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() }
                    pollProgress("topic_analysis", id, created, 1000) {
                        ((_topic.value as? Load.Ok)?.value?.status ?: "running") in setOf("queued", "running")
                    }
                }
                if (st == null || st !in setOf("queued", "running")) break
                delay(5000)
            }
            refreshCreditBanner()
            // Frisch fertige Analyse: die automatische Belegprüfung abwarten
            (_topic.value as? Load.Ok)?.value?.let { t ->
                val fresh = t.finishedAt?.let { attempt { java.time.Duration.between(java.time.OffsetDateTime.parse(it).toInstant(), java.time.Instant.now()).toMinutes() < 5 }.getOrNull() } == true
                if (t.status == "done" && t.verification == null && fresh) awaitVerification("topic", id)
            }
        }
    }

    fun closeTopic() {
        topicPoll?.cancel()
        progressJob?.cancel()
        _progress.value = null
        loadTopics()
    }

    // ---------- Dossiers ----------
    data class TickerState(
        val items: List<net.jandev.parallax.data.TickerItem> = emptyList(),
        val next: String? = null,
        val loading: Boolean = false,
        val error: String? = null,
        val live: Boolean = false,
        val fresh: Set<Long> = emptySet(),  // live eingetroffene Artikel (hervorgehoben)
    )

    private val _dossiers = MutableStateFlow<Load<List<net.jandev.parallax.data.Dossier>>>(Load.Loading)
    val dossiers: StateFlow<Load<List<net.jandev.parallax.data.Dossier>>> = _dossiers.asStateFlow()
    private val _dossier = MutableStateFlow<Load<net.jandev.parallax.data.DossierDetail>>(Load.Loading)
    val dossier: StateFlow<Load<net.jandev.parallax.data.DossierDetail>> = _dossier.asStateFlow()
    private val _ticker = MutableStateFlow(TickerState())
    val ticker: StateFlow<TickerState> = _ticker.asStateFlow()
    private val _dossierPreview = MutableStateFlow<Load<net.jandev.parallax.data.DossierPreview>?>(null)
    val dossierPreview: StateFlow<Load<net.jandev.parallax.data.DossierPreview>?> = _dossierPreview.asStateFlow()
    private var dossierPoll: Job? = null
    private var liveJob: Job? = null
    private var openDossierId: Long? = null

    fun loadDossiers() {
        val a = api ?: return
        viewModelScope.launch { _dossiers.value = attempt { Load.Ok(a.dossiers()) }.getOrElse { Load.Err(it.message ?: "Fehler") } }
    }

    /** Dossier laden (optional ältere Version); läuft ein Update, wird alle 3 s nachgeladen und der Fortschritt gezeigt. */
    fun openDossier(id: Long, version: Int? = null) {
        val a = api ?: return
        dossierPoll?.cancel()
        if (openDossierId != id) {
            _dossier.value = Load.Loading
            _ticker.value = TickerState()
            _dossierPreview.value = null
            openDossierId = id
            loadTicker()
        }
        dossierPoll = viewModelScope.launch {
            var wasRunning = false
            while (true) {
                val res = attempt { a.dossier(id, version) }
                res.onSuccess { _dossier.value = Load.Ok(it) }.onFailure { if (_dossier.value !is Load.Ok) _dossier.value = Load.Err(it.message ?: "Fehler") }
                val running = res.getOrNull()?.lastUpdateStatus == "running"
                if (running && progressJob?.isActive != true) {
                    pollProgress("dossier_update", id, java.time.Instant.now().minusSeconds(600), 1000) {
                        (_dossier.value as? Load.Ok)?.value?.lastUpdateStatus == "running"
                    }
                }
                if (!running) break
                wasRunning = true
                delay(3000)
            }
            if (wasRunning) { refreshCreditBanner(); _dossierPreview.value = null }
        }
    }

    fun loadTicker(more: Boolean = false) {
        val a = api ?: return
        val id = openDossierId ?: return
        val st = _ticker.value
        if (st.loading || (more && st.next == null)) return
        _ticker.update { it.copy(loading = true, error = null) }
        viewModelScope.launch {
            attempt { a.ticker(id, if (more) st.next else null) }
                .onSuccess { p -> _ticker.update { t -> t.copy(items = (if (more) t.items + p.items else p.items).distinctBy { it.articleId }, next = p.nextBefore, loading = false) } }
                .onFailure { e -> _ticker.update { it.copy(loading = false, error = e.message) } }
        }
    }

    /** Live-Verbindung (SSE) für das geöffnete Dossier; bei Abbruch nach 5 s neu verbinden. */
    fun startLive() {
        val a = api ?: return
        val id = openDossierId ?: return
        if (liveJob?.isActive == true) return
        liveJob = viewModelScope.launch {
            while (true) {
                _ticker.update { it.copy(live = true) }
                attempt {
                    a.tickerStream(id).collect { item ->
                        if (item.dossierId == id) _ticker.update { t ->
                            t.copy(items = (listOf(item) + t.items).distinctBy { it.articleId }, fresh = t.fresh + item.articleId)
                        }
                        (_dossier.value as? Load.Ok)?.value?.let { d -> _dossier.value = Load.Ok(d.copy(tickerTotal = d.tickerTotal + 1, ticker24h = d.ticker24h + 1)) }
                    }
                }
                _ticker.update { it.copy(live = false) }
                delay(5000)
            }
        }
    }

    fun stopLive() {
        liveJob?.cancel()
        liveJob = null
        _ticker.update { it.copy(live = false) }
    }

    fun closeDossier() {
        stopLive()
        dossierPoll?.cancel()
        progressJob?.cancel()
        _progress.value = null
        openDossierId = null
        loadDossiers()
    }

    suspend fun saveDossier(id: Long?, d: net.jandev.parallax.data.DossierIn): Result<net.jandev.parallax.data.Dossier> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { if (id == null) a.createDossier(d) else a.updateDossierDef(id, d) }.onSuccess {
            loadDossiers()
            if (id != null && id == openDossierId) { openDossierId = null; openDossier(id) }
        }
    }

    fun deleteDossier(id: Long) {
        val a = api ?: return
        viewModelScope.launch { attempt { a.deleteDossier(id) }; loadDossiers() }
    }

    suspend fun testMatch(m: net.jandev.parallax.data.MatchTest): Result<net.jandev.parallax.data.MatchResult> =
        api?.let { a -> attempt { a.testMatch(m) } } ?: Result.failure(IllegalStateException("Kein Server"))

    fun loadDossierPreview() {
        val a = api ?: return
        val id = openDossierId ?: return
        _dossierPreview.value = Load.Loading
        viewModelScope.launch { _dossierPreview.value = attempt { Load.Ok(a.dossierPreview(id)) }.getOrElse { Load.Err(it.message ?: "Fehler") } }
    }

    fun hideDossierPreview() { _dossierPreview.value = null }

    fun startDossierUpdate(model: String, overrideBudget: Boolean) {
        val a = api ?: return
        val id = openDossierId ?: return
        viewModelScope.launch {
            attempt { a.startDossierUpdate(id, net.jandev.parallax.data.DossierUpdateRequest(model, overrideBudget)) }
                .onSuccess {
                    (_dossier.value as? Load.Ok)?.value?.let { d -> _dossier.value = Load.Ok(d.copy(lastUpdateStatus = "running", lastUpdateDetail = null)) }
                    progressJob?.cancel()
                    pollProgress("dossier_update", id, java.time.Instant.now(), 1000) { (_dossier.value as? Load.Ok)?.value?.lastUpdateStatus == "running" }
                    openDossier(id)
                }
                .onFailure { e -> (_dossier.value as? Load.Ok)?.value?.let { d -> _dossier.value = Load.Ok(d.copy(lastUpdateStatus = "error", lastUpdateDetail = e.message)) } }
        }
    }

    // ---------- Überblick (Themen) ----------
    private val _overview = MutableStateFlow<Load<net.jandev.parallax.data.Overview>>(Load.Loading)
    val overview: StateFlow<Load<net.jandev.parallax.data.Overview>> = _overview.asStateFlow()
    private val _overviewRefreshing = MutableStateFlow(false)
    val overviewRefreshing: StateFlow<Boolean> = _overviewRefreshing.asStateFlow()
    private val _group = MutableStateFlow<Load<net.jandev.parallax.data.GroupDetail>>(Load.Loading)
    val group: StateFlow<Load<net.jandev.parallax.data.GroupDetail>> = _group.asStateFlow()
    private val _feedTab = MutableStateFlow(0)
    val feedTab: StateFlow<Int> = _feedTab.asStateFlow()

    fun setFeedTab(t: Int) { _feedTab.value = t }

    /** Zuletzt gewählter Bibliotheks-Tab (bleibt erhalten, solange die App läuft). */
    var libraryTab = -1

    private val _topicIndex = MutableStateFlow<Load<List<net.jandev.parallax.data.IndexSection>>>(Load.Loading)
    val topicIndex: StateFlow<Load<List<net.jandev.parallax.data.IndexSection>>> = _topicIndex.asStateFlow()

    fun loadTopicIndex() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.topicIndex() }.onSuccess { _topicIndex.value = Load.Ok(it) }
                .onFailure { if (_topicIndex.value !is Load.Ok) _topicIndex.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    fun loadOverview() {
        val a = api ?: return
        ensureBubbles()
        _overviewRefreshing.value = true
        viewModelScope.launch {
            attempt { a.overview() }
                .onSuccess { _overview.value = Load.Ok(it) }
                .onFailure { if (_overview.value !is Load.Ok) _overview.value = Load.Err(it.message ?: "Fehler") }
            _overviewRefreshing.value = false
        }
    }

    fun openGroup(id: Long) {
        val a = api ?: return
        _group.value = Load.Loading
        viewModelScope.launch { _group.value = attempt { Load.Ok(a.group(id)) }.getOrElse { Load.Err(it.message ?: "Fehler") } }
    }

    private val _grouping = MutableStateFlow<Load<net.jandev.parallax.data.GroupingConfig>>(Load.Loading)
    val grouping: StateFlow<Load<net.jandev.parallax.data.GroupingConfig>> = _grouping.asStateFlow()

    fun loadGrouping() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.groupingConfig() }.onSuccess { _grouping.value = Load.Ok(it) }
                .onFailure { if (_grouping.value !is Load.Ok) _grouping.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveGrouping(g: net.jandev.parallax.data.GroupingSettings): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { _grouping.value = Load.Ok(a.saveGrouping(g)) }
    }

    /** Sofort einordnen; danach den Status nachladen, bis der Lauf durch ist (max. ~3 Min.). */
    fun runGroupingNow(overrideBudget: Boolean = false) {
        val a = api ?: return
        val before = (_grouping.value as? Load.Ok)?.value?.status?.lastRunAt
        viewModelScope.launch {
            attempt { a.runGrouping(overrideBudget) }
            repeat(60) {
                delay(3000)
                val cfg = attempt { a.groupingConfig() }.getOrNull() ?: return@repeat
                _grouping.value = Load.Ok(cfg)
                if (cfg.status.lastRunAt != before) { loadOverview(); refreshCreditBanner(); return@launch }
            }
        }
    }
    // ---------- KI-Feinzuordnung ----------
    private val _clusterJudge = MutableStateFlow<Load<net.jandev.parallax.data.ClusterJudgeConfig>>(Load.Loading)
    val clusterJudge: StateFlow<Load<net.jandev.parallax.data.ClusterJudgeConfig>> = _clusterJudge.asStateFlow()

    fun loadClusterJudge() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.clusterJudge() }.onSuccess { _clusterJudge.value = Load.Ok(it) }
                .onFailure { if (_clusterJudge.value !is Load.Ok) _clusterJudge.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveClusterJudge(c: net.jandev.parallax.data.ClusterJudgeSettings): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { _clusterJudge.value = Load.Ok(a.saveClusterJudge(c)) }
    }

    /** Sofort prüfen; Status nachladen, bis der Lauf durch ist (max. ~3 Min.). */
    fun runClusterJudgeNow(overrideBudget: Boolean = false) {
        val a = api ?: return
        val before = (_clusterJudge.value as? Load.Ok)?.value?.status?.lastRunAt
        viewModelScope.launch {
            attempt { a.runClusterJudge(overrideBudget) }
            repeat(60) {
                delay(3000)
                val cfg = attempt { a.clusterJudge() }.getOrNull() ?: return@repeat
                _clusterJudge.value = Load.Ok(cfg)
                if (cfg.status.lastRunAt != before) { refreshCreditBanner(); return@launch }
            }
        }
    }

    // ---------- Recherche-Assistent ----------
    private val _chats = MutableStateFlow<Load<List<net.jandev.parallax.data.ChatSession>>>(Load.Loading)
    val chats: StateFlow<Load<List<net.jandev.parallax.data.ChatSession>>> = _chats.asStateFlow()
    private val _chat = MutableStateFlow(ChatUi())
    val chat: StateFlow<ChatUi> = _chat.asStateFlow()
    private val _chatSettings = MutableStateFlow<Load<net.jandev.parallax.data.ChatSettings>>(Load.Loading)
    val chatSettings: StateFlow<Load<net.jandev.parallax.data.ChatSettings>> = _chatSettings.asStateFlow()
    private var chatJob: Job? = null

    fun loadChats() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.chatSessions() }.onSuccess { _chats.value = Load.Ok(it) }
                .onFailure { if (_chats.value !is Load.Ok) _chats.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    fun loadChatSettings() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.chatSettings() }.onSuccess { _chatSettings.value = Load.Ok(it) }
                .onFailure { if (_chatSettings.value !is Load.Ok) _chatSettings.value = Load.Err(it.message ?: "Fehler") }
            if ((_llm.value as? Load.Ok) == null) loadLlm()
        }
    }

    suspend fun saveChatSettings(u: net.jandev.parallax.data.ChatSettingsUpdate): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { _chatSettings.value = Load.Ok(a.saveChatSettings(u)) }
    }

    /** Gespräch öffnen (id) oder neues mit Kontext anlegen (kind/id/title, z. B. aus einer Story). */
    fun openChat(id: Long?, context: Map<String, String> = emptyMap(), firstQuestion: String? = null, depth: String = "") {
        val a = api ?: return
        chatJob?.cancel()
        if (id == null) {
            // neues Gespräch erst beim ersten Senden anlegen (keine leeren Gespräche)
            _chat.value = ChatUi(context = context, depth = depth)
            if (firstQuestion != null) sendChat(firstQuestion)
            return
        }
        _chat.value = ChatUi(loading = true, context = context)
        viewModelScope.launch {
            attempt {
                if (id != null) a.chat(id)
                else {
                    // neues Gespräch erst beim ersten Senden anlegen (keine leeren Gespräche)
                    null
                }
            }.onSuccess { d -> _chat.value = ChatUi(detail = d, context = context) ; if (firstQuestion != null) sendChat(firstQuestion) }
                .onFailure { _chat.value = ChatUi(error = it.message ?: "Fehler") }
        }
    }

    /** „Behauptung prüfen“: neues Gespräch im Prüfmodus (Server: CLAIM_PROMPT) mit der Aussage als erster Nachricht. */
    fun checkClaim(claim: String, source: String?, depth: String = "") {
        // volle Behauptung zusätzlich im Kontext: der Server nimmt sie, falls die erste Nachricht leer ankommt
        val ctx = buildMap { put("kind", "claim"); put("title", claim.take(80)); put("text", claim.take(6000)); source?.let { put("source", it) } }
        openChat(null, ctx, firstQuestion = claim, depth = depth)
    }

    fun deleteChat(id: Long) {
        val a = api ?: return
        viewModelScope.launch { attempt { a.deleteChat(id) }; loadChats() }
    }

    private fun reloadChat(id: Long, error: String? = null, budgetBlocked: Boolean = false) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.chat(id) }.onSuccess { d -> _chat.update { it.copy(detail = d, live = null, busy = false, error = error, budgetBlocked = budgetBlocked) } }
                .onFailure { e -> _chat.update { it.copy(live = null, busy = false, error = error ?: e.message, budgetBlocked = budgetBlocked) } }
            refreshCreditBanner()
        }
    }

    /** SSE-Ereignisse einer laufenden Antwort in den Live-Zustand übernehmen; am Ende Gespräch neu laden. */
    private fun runStream(sessionId: Long, flow: kotlinx.coroutines.flow.Flow<Pair<String, String>>) {
        chatJob = viewModelScope.launch {
            var err: String? = null
            var budgetHit = false
            attempt {
                flow.collect { (ev, data) ->
                    val j = net.jandev.parallax.data.ApiJson
                    when (ev) {
                        "text" -> { val d = j.decodeFromString<net.jandev.parallax.data.ChatDelta>(data).delta
                            _chat.update { it.copy(live = it.live?.copy(text = it.live.text + d, thinking = false)) } }
                        "thinking" -> _chat.update { it.copy(live = it.live?.copy(thinking = true)) }
                        // kritische Durchsicht hat offene Punkte gefunden: der Entwurf wird durch die überarbeitete Antwort ersetzt
                        "review" -> _chat.update { it.copy(live = it.live?.copy(text = "", thinking = true)) }
                        "round" -> _chat.update { it.copy(live = it.live?.copy(thinking = true, text = if (it.live.text.isEmpty()) "" else it.live.text + "\n\n")) }
                        "tool" -> { val t = j.decodeFromString<net.jandev.parallax.data.ChatToolEvent>(data)
                            _chat.update { st ->
                                val l = st.live ?: return@update st
                                val idx = l.tools.indexOfLast { it.name == t.name && it.status != "done" && it.status != "failed" }
                                val tools = if (idx >= 0) l.tools.toMutableList().also { it[idx] = t } else l.tools + t
                                st.copy(live = l.copy(tools = tools))
                            } }
                        "attachment" -> { val att = j.decodeFromString<net.jandev.parallax.data.ChatAttachment>(data)
                            _chat.update { it.copy(live = it.live?.copy(attachments = it.live.attachments + att)) } }
                        "confirm", "action" -> { val act = j.decodeFromString<net.jandev.parallax.data.ChatAction>(data)
                            _chat.update { it.copy(live = it.live?.copy(actions = it.live.actions.filter { a -> a.id != act.id } + act)) } }
                        "error" -> j.decodeFromString<net.jandev.parallax.data.ChatError>(data).let { e -> err = e.message; budgetHit = e.code == "budget" }
                    }
                }
            }.onFailure { if (it !is kotlinx.coroutines.CancellationException) err = it.message ?: "Verbindung abgebrochen" }
            // abgebrochen (anderes Gespräch geöffnet): nicht das alte Gespräch zurückladen
            if (!kotlinx.coroutines.currentCoroutineContext().isActive) return@launch
            reloadChat(sessionId, err, budgetHit)
            loadChats()
        }
    }

    fun sendChat(text: String) {
        val a = api ?: return
        val q = text.trim()
        if (q.isEmpty() || _chat.value.busy) return
        _chat.update { it.copy(busy = true, error = null, budgetBlocked = false, live = LiveTurn(userText = q, thinking = true)) }
        viewModelScope.launch {
            val st = _chat.value
            val id = st.detail?.id ?: attempt { a.createChat(net.jandev.parallax.data.ChatSessionIn("", st.context)) }
                .getOrElse { e -> _chat.update { it.copy(busy = false, live = null, error = e.message) }; return@launch }.id
                .also { newId -> _chat.update { it.copy(detail = net.jandev.parallax.data.ChatDetail(newId, model = "")) } }
            runStream(id, a.chatAsk(id, q, st.depth))
        }
    }

    fun decideChat(actionId: Long, confirm: Boolean, model: String, overrideBudget: Boolean) {
        val a = api ?: return
        val id = _chat.value.detail?.id ?: return
        if (_chat.value.busy) return
        _chat.update { it.copy(busy = true, error = null, budgetBlocked = false, live = LiveTurn(thinking = confirm)) }
        runStream(id, a.chatDecide(actionId, net.jandev.parallax.data.ChatDecision(if (confirm) "confirm" else "decline", model, overrideBudget)))
    }

    /** Nach „Tagesbudget des Assistenten erreicht“: bestätigt über das Budget hinaus weitermachen. */
    fun continueChatOverBudget() {
        val a = api ?: return
        val id = _chat.value.detail?.id ?: return
        if (_chat.value.busy) return
        _chat.update { it.copy(busy = true, error = null, budgetBlocked = false, live = LiveTurn(thinking = true)) }
        runStream(id, a.chatContinue(id, true))
    }

    /** Belegprüfung einer Prüfantwort trotz erreichtem Prüf-Tagesbudget; lädt das Gespräch nach, bis sie da ist. */
    fun verifyChatMessage(messageId: Long) {
        val a = api ?: return
        val id = _chat.value.detail?.id ?: return
        viewModelScope.launch {
            attempt { a.verifyChatMessage(messageId, true) }.onFailure { e -> _chat.update { it.copy(error = e.message) }; return@launch }
            repeat(24) {
                delay(5000)
                val d = attempt { a.chat(id) }.getOrNull() ?: return@repeat
                if (_chat.value.detail?.id != id) return@launch
                _chat.update { it.copy(detail = d) }
                if (d.items.firstOrNull { m -> m.id == messageId }?.verification?.status != "budget") { refreshCreditBanner(); return@launch }
            }
        }
    }

    /** Recherchetiefe für die nächste Frage ("" = zuletzt im Gespräch gewählt bzw. Standard aus den Einstellungen). */
    fun setChatDepth(depth: String) = _chat.update { it.copy(depth = depth) }

    fun stopChatStream() { chatJob?.cancel(); _chat.value.detail?.id?.let { reloadChat(it) } }

    suspend fun chatPdf(path: String): Pair<String, ByteArray> = (api ?: error("Kein Server")).downloadPdf(path)

    // ---------- Erklärstufen ----------
    suspend fun explain(kind: String, refId: Long, level: String) =
        attempt { req().explain(net.jandev.parallax.data.ExplainIn(kind, refId, level, false)) }

    // ---------- Creator-Modus ----------
    suspend fun creatorPreview(b: net.jandev.parallax.data.CreatorIn) = attempt { req().creatorPreview(b) }
    suspend fun creatorCreate(b: net.jandev.parallax.data.CreatorIn) = attempt { req().creatorCreate(b) }.also { refreshCreditBanner() }
    suspend fun creatorHistory(kind: String, refId: Long) = attempt { req().creatorHistory(kind, refId) }
    suspend fun creatorGet(id: Long) = attempt { req().creatorGet(id) }
    suspend fun creatorDeck(id: Long, fmt: String) = attempt { req().creatorDeck(id, fmt) }
    suspend fun creatorOverview() = attempt { req().creatorOverview() }
    suspend fun creatorRevise(id: Long, target: String, action: String) =
        attempt { req().creatorRevise(id, net.jandev.parallax.data.CreatorReviseIn(target, action)) }.also { refreshCreditBanner() }
    suspend fun creatorStatus(id: Long, status: String) = attempt { req().creatorStatus(id, status) }
    suspend fun creatorEdit(id: Long, b: net.jandev.parallax.data.CreatorEditIn) = attempt { req().creatorEdit(id, b) }
    suspend fun creatorRecheck(id: Long, neutrality: Boolean, overrideBudget: Boolean = false) =
        attempt { req().creatorRecheck(id, neutrality, overrideBudget) }.also { refreshCreditBanner() }
    suspend fun creatorSettings() = attempt { req().creatorSettings() }
    suspend fun creatorVideo(id: Long) = attempt { req().creatorVideo(id) }
    suspend fun creatorVideoRender(id: Long, voice: Boolean, fmt: String, story: Boolean) = attempt { req().creatorVideoRender(id, voice, fmt, story) }
    suspend fun creatorScenes(id: Long, fmt: String, story: Boolean) = attempt { req().creatorScenes(id, fmt, story) }
    suspend fun creatorStoryboard(id: Long) = attempt { req().creatorStoryboard(id) }
    suspend fun creatorStoryboardMake(id: Long, model: String?, override: Boolean) =
        attempt { req().creatorStoryboardMake(id, model, override) }.also { refreshCreditBanner() }
    suspend fun creatorStoryboardSave(id: Long, beats: List<net.jandev.parallax.data.CreatorBeat>) = attempt { req().creatorStoryboardSave(id, beats) }
    suspend fun creatorStoryboardDelete(id: Long) = attempt { req().creatorStoryboardDelete(id) }

    /** Fertiges Video in den Export-Cache laden (je Fassung einmal) → Datei zum Abspielen und Teilen. */
    suspend fun creatorVideoFile(ctx: android.content.Context, id: Long, fmt: String, hash: String) = attempt {
        val dir = java.io.File(ctx.cacheDir, "exports").apply { mkdirs() }
        val f = java.io.File(dir, "parallax-video-$id-$fmt-$hash.mp4")
        if (!f.exists()) {
            dir.listFiles()?.filter { it.name.startsWith("parallax-video-$id-$fmt-") }?.forEach { it.delete() }
            req().downloadToFile("/creator/$id/video.mp4?fmt=$fmt", f)
        }
        f
    }
    suspend fun saveCreatorSettings(b: net.jandev.parallax.data.CreatorSettings) = attempt { req().saveCreatorSettings(b) }

    // ---------- Recherche-Projekte ----------
    private fun req(): net.jandev.parallax.data.Api = api ?: error("Kein Server")
    suspend fun projects() = attempt { req().projects() }
    suspend fun project(id: Long) = attempt { req().project(id) }
    suspend fun createProject(name: String) = attempt { req().createProject(net.jandev.parallax.data.ProjectIn(name, null)) }
    suspend fun deleteProject(id: Long) = attempt { req().deleteProject(id) }
    suspend fun addToProject(projectId: Long, kind: String, refId: Long? = null, refText: String? = null, title: String? = null, note: String? = null) =
        attempt { req().addProjectItem(projectId, net.jandev.parallax.data.ProjectItemIn(kind, refId, refText, title, note)) }
    suspend fun updateProjectNote(projectId: Long, itemId: Long, note: String) =
        attempt { req().updateProjectItem(projectId, itemId, net.jandev.parallax.data.ProjectNoteIn(note, null)) }
    suspend fun deleteProjectItem(projectId: Long, itemId: Long) = attempt { req().deleteProjectItem(projectId, itemId) }
    suspend fun bibliography(projectId: Long, style: String) = attempt { req().bibliography(projectId, style) }

    // ---------- Akteure ----------
    suspend fun actor(name: String, days: Int): Result<net.jandev.parallax.data.ActorProfile> =
        attempt { (api ?: error("Kein Server")).actor(name, days) }
    suspend fun actorInsights(name: String, days: Int): Result<net.jandev.parallax.data.ActorInsights> =
        attempt { (api ?: error("Kein Server")).actorInsights(name, days) }

    // ---------- Einblicke ----------
    suspend fun insightTopics(days: Int, category: String?): Result<net.jandev.parallax.data.AttentionMap> =
        attempt { (api ?: error("Kein Server")).insightTopics(days, category) }
    suspend fun insightNames(days: Int, persons: Boolean): Result<net.jandev.parallax.data.AttentionMap> =
        attempt { (api ?: error("Kein Server")).insightNames(days, persons) }
    suspend fun actorRelations(name: String, days: Int): Result<net.jandev.parallax.data.ActorRelations> =
        attempt { (api ?: error("Kein Server")).actorRelations(name, days) }
    suspend fun startActorRelations(name: String, days: Int, override: Boolean = false, level: String = "top", refresh: Boolean = false): Result<Unit> =
        attempt { (api ?: error("Kein Server")).startActorRelations(name, days, override, level, refresh) }
    suspend fun insightsAi(): Result<net.jandev.parallax.data.InsightsAiSettings> = attempt { (api ?: error("Kein Server")).insightsAi() }
    suspend fun setInsightsAi(enabled: Boolean): Result<net.jandev.parallax.data.InsightsAiSettings> =
        attempt { (api ?: error("Kein Server")).setInsightsAi(enabled) }
    suspend fun runNormalize(): Result<Unit> = attempt { (api ?: error("Kein Server")).runNormalize() }

    /** Gesamtnetz je Zeitraum im Speicher halten (mehrere MB; nicht bei jedem Tab-Wechsel neu laden). */
    private val globalNets = mutableMapOf<Int, Pair<Long, net.jandev.parallax.data.GlobalNetRaw>>()
    suspend fun globalNetwork(days: Int, force: Boolean = false): Result<net.jandev.parallax.data.GlobalNetRaw> {
        val hit = globalNets[days]
        if (!force && hit != null && System.currentTimeMillis() - hit.first < 30 * 60_000) return Result.success(hit.second)
        // mehrere MB JSON: nicht auf dem UI-Thread entpacken
        return kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Default) { attempt { (api ?: error("Kein Server")).globalNetwork(days) } }.onSuccess { if (it.status == null) globalNets[days] = System.currentTimeMillis() to it }
    }
    suspend fun actorSuggest(q: String): Result<List<net.jandev.parallax.data.ActorSuggestion>> =
        attempt { (api ?: error("Kein Server")).actorSuggest(q) }

    // ---------- Studien-Archiv ----------
    suspend fun studies(q: String?, offset: Int = 0): Result<net.jandev.parallax.data.StudyPage> =
        attempt { (api ?: error("Kein Server")).studies(q, offset) }
    suspend fun study(id: Long): Result<net.jandev.parallax.data.StudyDetail> = attempt { (api ?: error("Kein Server")).study(id) }

    // ---------- Vorlesen & Audio-Briefings ----------
    private val _speechBusy = MutableStateFlow<String?>(null)  // Fehlermeldung oder null
    val speechError: StateFlow<String?> = _speechBusy.asStateFlow()

    /** Sprechtext laden (story/topic/dossier/article) und vorlesen. */
    fun listen(kind: String, id: Long) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.speech(kind, id) }
                .onSuccess { net.jandev.parallax.audio.Tts.load(getApplication(), it) }
                .onFailure { _speechBusy.value = "Vorlesen fehlgeschlagen: ${it.message}" }
        }
    }

    /** Freien Text (z. B. Chat-Antwort) vorlesen – der Server bereitet ihn sprechgerecht auf. */
    fun listenText(title: String, text: String) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.speechText(net.jandev.parallax.data.SpeechTextIn(title.take(300), text.take(60000))) }
                .onSuccess { net.jandev.parallax.audio.Tts.load(getApplication(), it, fromStart = true) }
                .onFailure { _speechBusy.value = "Vorlesen fehlgeschlagen: ${it.message}" }
        }
    }

    fun clearSpeechError() { _speechBusy.value = null }

    private val _briefings = MutableStateFlow<Load<List<net.jandev.parallax.data.BriefingSummary>>>(Load.Loading)
    val briefings: StateFlow<Load<List<net.jandev.parallax.data.BriefingSummary>>> = _briefings.asStateFlow()
    private val _briefing = MutableStateFlow<net.jandev.parallax.data.BriefingDetail?>(null)
    val briefing: StateFlow<net.jandev.parallax.data.BriefingDetail?> = _briefing.asStateFlow()
    private val _briefingConfig = MutableStateFlow<Load<net.jandev.parallax.data.BriefingConfig>>(Load.Loading)
    val briefingConfig: StateFlow<Load<net.jandev.parallax.data.BriefingConfig>> = _briefingConfig.asStateFlow()

    fun loadBriefings() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.briefings() }.onSuccess { _briefings.value = Load.Ok(it) }
                .onFailure { if (_briefings.value !is Load.Ok) _briefings.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    /** Briefing laden, als gehört markieren und vorlesen. */
    fun playBriefing(id: Long, autoplay: Boolean = true) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.briefing(id) }.onSuccess { b ->
                _briefing.value = b
                net.jandev.parallax.audio.Tts.load(getApplication(), b.speech, autoplay = autoplay)
                if (!b.heard) { attempt { a.briefingHeard(id) }; loadBriefings() }
            }.onFailure { _speechBusy.value = "Briefing konnte nicht geladen werden: ${it.message}" }
        }
    }

    /** Wegen Tagesbudget fehlgeschlagenes Briefing bewusst über das Budget neu erzeugen; nachladen, bis es fertig ist. */
    fun retryBriefingOverBudget(id: Long) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.retryBriefing(id, true) }.onFailure { _speechBusy.value = "Briefing konnte nicht gestartet werden: ${it.message}"; return@launch }
            loadBriefings()
            repeat(48) {
                delay(5000)
                val list = attempt { a.briefings() }.getOrNull() ?: return@repeat
                _briefings.value = Load.Ok(list)
                if (list.firstOrNull { it.id == id }?.status != "running") { refreshCreditBanner(); return@launch }
            }
        }
    }

    fun deleteBriefing(id: Long) {
        val a = api ?: return
        viewModelScope.launch { attempt { a.deleteBriefing(id) }; loadBriefings() }
    }

    suspend fun briefingPreview(hours: Int, minutes: Int): Result<net.jandev.parallax.data.BriefingPreview> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.briefingPreview(net.jandev.parallax.data.BriefingPeriod(hours, minutes)) }
    }

    /** Manuelles Briefing anstoßen und nachladen, bis es fertig ist (max. ~4 Min.). */
    suspend fun createBriefing(hours: Int, minutes: Int, model: String, overrideBudget: Boolean): Result<Long> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.createBriefing(net.jandev.parallax.data.BriefingCreate(hours, minutes, model, overrideBudget)).id }.onSuccess { id ->
            loadBriefings()
            viewModelScope.launch {
                repeat(48) {
                    delay(5000)
                    val list = attempt { a.briefings() }.getOrNull() ?: return@repeat
                    _briefings.value = Load.Ok(list)
                    if (list.firstOrNull { it.id == id }?.status != "running") { refreshCreditBanner(); return@launch }
                }
            }
        }
    }

    fun loadBriefingConfig() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.briefingConfig() }.onSuccess { _briefingConfig.value = Load.Ok(it) }
                .onFailure { if (_briefingConfig.value !is Load.Ok) _briefingConfig.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveBriefingSettings(b: net.jandev.parallax.data.BriefingSettings): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { _briefingConfig.value = Load.Ok(a.saveBriefingSettings(b)) }
    }

    // ---------- System & Datenhaltung ----------
    private val _system = MutableStateFlow<Load<net.jandev.parallax.data.SystemStatus>>(Load.Loading)
    val system: StateFlow<Load<net.jandev.parallax.data.SystemStatus>> = _system.asStateFlow()

    fun loadSystem() {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.systemStatus() }.onSuccess { _system.value = Load.Ok(it) }
                .onFailure { if (_system.value !is Load.Ok) _system.value = Load.Err(it.message ?: "Fehler") }
        }
    }

    suspend fun saveSystemSettings(v: net.jandev.parallax.data.SystemSettings): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.saveSystemSettings(v) }.map { loadSystem() }
    }

    /** Backup auslösen; der Backup-Container prüft jede Minute → nach ~70 s Status neu laden. */
    suspend fun backupNow(): Result<Unit> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.backupNow() }.onSuccess { loadSystem(); viewModelScope.launch { delay(70_000); loadSystem() } }
    }

    suspend fun retentionNow(): Result<net.jandev.parallax.data.RetentionResult> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.retentionNow() }.onSuccess { loadSystem() }
    }

    fun setDossierNotify(id: Long, on: Boolean) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.setDossierNotify(id, on) }.onSuccess {
                (_dossier.value as? Load.Ok)?.value?.let { d -> if (d.id == id) _dossier.value = Load.Ok(d.copy(notify = on)) }
            }
        }
    }

    suspend fun uploadSourceLogin(id: Int, txt: String): Result<Source> {
        val a = api ?: return Result.failure(IllegalStateException("Kein Server"))
        return attempt { a.uploadSourceLogin(id, txt) }.onSuccess { upd ->
            (_sources.value as? Load.Ok)?.value?.let { cur -> _sources.value = Load.Ok(cur.map { if (it.id == upd.id) upd else it }) }
        }
    }

    fun deleteSourceLogin(id: Int) {
        val a = api ?: return
        viewModelScope.launch {
            attempt { a.deleteSourceLogin(id) }.onSuccess { upd ->
                (_sources.value as? Load.Ok)?.value?.let { cur -> _sources.value = Load.Ok(cur.map { if (it.id == upd.id) upd else it }) }
            }
        }
    }
}

/** Zustand des geöffneten Gesprächs: gespeicherter Verlauf + gerade gestreamte Antwort. */
data class ChatUi(
    val detail: net.jandev.parallax.data.ChatDetail? = null,
    val context: Map<String, String> = emptyMap(),
    val loading: Boolean = false,
    val busy: Boolean = false,
    val live: LiveTurn? = null,
    val error: String? = null,
    val budgetBlocked: Boolean = false,  // letzter Abbruch wegen Tagesbudget → „Trotzdem fortfahren“ anbieten
    val depth: String = "",  // gewählte Recherchetiefe für die nächste Frage ("" = Standard)
)

data class LiveTurn(
    val userText: String? = null,
    val text: String = "",
    val thinking: Boolean = false,
    val tools: List<net.jandev.parallax.data.ChatToolEvent> = emptyList(),
    val actions: List<net.jandev.parallax.data.ChatAction> = emptyList(),
    val attachments: List<net.jandev.parallax.data.ChatAttachment> = emptyList(),
)


const val ALL_MIN_SOURCES = 3

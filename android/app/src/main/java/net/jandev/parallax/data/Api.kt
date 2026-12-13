package net.jandev.parallax.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNamingStrategy
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(val code: Int, message: String) : IOException(message)

@OptIn(ExperimentalSerializationApi::class)
val ApiJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    namingStrategy = JsonNamingStrategy.SnakeCase
}

/** FastAPI liefert Fehler als {"detail": "..."}; den Text anzeigen statt rohem JSON. */
internal fun errorMessage(code: Int, body: String): String {
    val detail = runCatching {
        (ApiJson.parseToJsonElement(body) as kotlinx.serialization.json.JsonObject)["detail"]
            ?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
    }.getOrNull()
    return detail ?: "HTTP $code: ${body.take(200)}"
}

/** Schlanker REST-Client für das Parallax-Backend (Bearer-Token, JSON). */
class Api(private val baseUrl: String, private val token: String) {
    private val client = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    private fun url(path: String, query: Map<String, String?> = emptyMap()): HttpUrl {
        val b = (baseUrl.trimEnd('/') + path).toHttpUrl().newBuilder()
        query.forEach { (k, v) -> if (v != null) b.addQueryParameter(k, v) }
        return b.build()
    }

    /** Für lange KI-Aufrufe (Langform-Skript mit Kapiteln, Storyboard langer Videos): bis zu 15 Minuten auf die Antwort warten. */
    private val slowClient by lazy { client.newBuilder().readTimeout(15, TimeUnit.MINUTES).build() }

    private suspend fun call(req: Request, slow: Boolean = false): String = withContext(Dispatchers.IO) {
        (if (slow) slowClient else client).newCall(req.newBuilder().header("Authorization", "Bearer $token").build()).execute().use { r ->
            val body = r.body.string()
            if (!r.isSuccessful) throw ApiException(r.code, errorMessage(r.code, body))
            body
        }
    }

    private suspend inline fun <reified T> get(path: String, query: Map<String, String?> = emptyMap()): T =
        ApiJson.decodeFromString(call(Request.Builder().url(url(path, query)).build()))

    private suspend inline fun <reified B, reified T> patch(path: String, body: B): T {
        val json = ApiJson.encodeToString(body).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url(path)).patch(json).build()))
    }

    private suspend inline fun <reified B, reified T> put(path: String, body: B): T {
        val json = ApiJson.encodeToString(body).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url(path)).put(json).build()))
    }

    suspend fun health(): Boolean = runCatching { call(Request.Builder().url(url("/health")).build()); true }.getOrDefault(false)
    suspend fun bubbles(): List<Bubble> = get("/bubbles")
    suspend fun stories(filter: String, cursor: String? = null, query: String? = null, minSources: Int? = null): StoryPage =
        get("/stories", mapOf("filter" to filter, "cursor" to cursor, "q" to query?.ifBlank { null }, "min_sources" to minSources?.toString()))

    // ---------- Überblick / Themen ----------
    suspend fun overview(): Overview = get("/overview")
    suspend fun group(id: Long): GroupDetail = get("/groups/$id")
    suspend fun topicIndex(): List<IndexSection> = get("/groups")
    suspend fun groupingConfig(): GroupingConfig = get("/settings/grouping")
    suspend fun saveGrouping(g: GroupingSettings): GroupingConfig {
        val json = ApiJson.encodeToString(g).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/grouping")).put(json).build()))
    }
    suspend fun runGrouping(overrideBudget: Boolean = false) {
        call(Request.Builder().url(url("/grouping/run", mapOf("override_budget" to overrideBudget.toString()))).post(ByteArray(0).toRequestBody()).build())
    }
    suspend fun clusterJudge(): ClusterJudgeConfig = get("/settings/cluster-judge")
    suspend fun saveClusterJudge(c: ClusterJudgeSettings): ClusterJudgeConfig {
        val json = ApiJson.encodeToString(c).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/cluster-judge")).put(json).build()))
    }
    suspend fun runClusterJudge(overrideBudget: Boolean = false) {
        call(Request.Builder().url(url("/cluster-judge/run", mapOf("override_budget" to overrideBudget.toString()))).post(ByteArray(0).toRequestBody()).build())
    }
    suspend fun story(id: Long): StoryDetail = get("/stories/$id")
    suspend fun sources(): List<Source> = get("/sources")
    suspend fun setSourceActive(id: Int, active: Boolean): Source = patch("/sources/$id", mapOf("active" to active))
    suspend fun patchSource(id: Int, p: SourcePatch): Source = patch("/sources/$id", p)
    suspend fun discoverSource(url: String): SourceDiscovery = get("/sources/discover", mapOf("url" to url))
    suspend fun addSource(r: AddSourceRequest): Source = post("/sources/add", r)
    suspend fun deleteSource(id: Int) = send("DELETE", "/sources/$id")
    suspend fun mediaSettings(): MediaSettings = get("/settings/media")
    suspend fun saveMediaSettings(u: MediaSettingsUpdate): MediaSettings {
        val json = ApiJson.encodeToString(u).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/media")).put(json).build()))
    }
    /** Netscape-cookies.txt des Google-Kontos hochladen; Server prüft sofort. */
    suspend fun uploadYoutubeCookies(txt: String): CookieResult =
        ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/youtube/cookies")).put(txt.toRequestBody("text/plain".toMediaType())).build()))
    suspend fun deleteYoutubeCookies() = send("DELETE", "/settings/youtube/cookies")
    suspend fun articleText(id: Long): ArticleText = get("/articles/$id/text")
    suspend fun transcriptQueue(): TranscriptQueue = get("/media/transcripts")

    suspend fun llmSettings(): LlmSettings = get("/settings/llm")
    suspend fun saveLlmSettings(s: LlmSettings): LlmSettings {
        val json = ApiJson.encodeToString(s).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/llm")).put(json).build()))
    }
    suspend fun models(): List<ModelInfo> = get("/llm/models")
    suspend fun autoStatus(): AutoStatus = get("/llm/auto")
    suspend fun translateThinking(kind: String, id: Long): TranslateResult =
        ApiJson.decodeFromString(call(Request.Builder().url(url("/thinking/translate", mapOf("kind" to kind, "id" to id.toString()))).post(ByteArray(0).toRequestBody()).build()))

    suspend fun explain(b: ExplainIn): ExplainOut = post("/explain", b)
    suspend fun creatorPreview(b: CreatorIn): CreatorPreview = post("/creator/preview", b)
    suspend fun creatorCreate(b: CreatorIn): CreatorOut = post("/creator", b, slow = true)
    suspend fun creatorGet(id: Long): CreatorOut = get("/creator/$id")
    suspend fun creatorOverview(): List<CreatorSummary> = get("/creator/overview")
    suspend fun creatorRevise(id: Long, b: CreatorReviseIn): CreatorOut = post("/creator/$id/revise", b)
    suspend fun creatorStatus(id: Long, status: String): CreatorOut = put("/creator/$id/status", CreatorStatusIn(status))
    suspend fun creatorEdit(id: Long, b: CreatorEditIn): CreatorOut = put("/creator/$id", b)
    suspend fun creatorRecheck(id: Long, neutrality: Boolean, overrideBudget: Boolean = false): CreatorOut =
        post("/creator/$id/check", CreatorCheckIn(neutrality, overrideBudget))
    suspend fun creatorDeck(id: Long, fmt: String): CreatorDeck = get("/creator/$id/deck", mapOf("fmt" to fmt))
    suspend fun creatorSettings(): CreatorSettings = get("/settings/creator")
    suspend fun creatorVideo(id: Long): CreatorVideos = get("/creator/$id/video")
    suspend fun creatorVideoRender(id: Long, voice: Boolean, fmt: String, story: Boolean): CreatorVideo =
        post("/creator/$id/video", CreatorVideoIn(voice, fmt, story))
    suspend fun creatorScenes(id: Long, fmt: String, story: Boolean): CreatorScenes =
        get("/creator/$id/video/scenes", mapOf("fmt" to fmt, "story" to story.toString()))
    suspend fun creatorStoryboard(id: Long): CreatorStoryboard = get("/creator/$id/storyboard")
    suspend fun creatorStoryboardMake(id: Long, model: String?, override: Boolean): CreatorStoryboard =
        post("/creator/$id/storyboard", CreatorStoryboardIn(model, override), slow = true)
    suspend fun creatorStoryboardSave(id: Long, beats: List<CreatorBeat>): CreatorStoryboard =
        put("/creator/$id/storyboard", CreatorStoryboardEdit(beats.map { it.copy(check = null) }))
    suspend fun creatorStoryboardDelete(id: Long) = send("DELETE", "/creator/$id/storyboard")
    suspend fun saveCreatorSettings(b: CreatorSettings): CreatorSettings = put("/settings/creator", b)
    suspend fun creatorHistory(kind: String, refId: Long): List<CreatorOut> = get("/creator", mapOf("kind" to kind, "ref_id" to refId.toString()))
    suspend fun projects(): List<ProjectSummary> = get("/projects")
    suspend fun project(id: Long): ProjectDetail = get("/projects/$id")
    suspend fun createProject(p: ProjectIn): ProjectSummary = post("/projects", p)
    suspend fun deleteProject(id: Long) = send("DELETE", "/projects/$id")
    suspend fun addProjectItem(id: Long, i: ProjectItemIn): ProjectItemOut = post("/projects/$id/items", i)
    suspend fun updateProjectItem(id: Long, itemId: Long, n: ProjectNoteIn): ProjectItemOut = patch("/projects/$id/items/$itemId", n)
    suspend fun deleteProjectItem(id: Long, itemId: Long) = send("DELETE", "/projects/$id/items/$itemId")
    suspend fun bibliography(id: Long, style: String): String =
        call(Request.Builder().url(url("/projects/$id/bibliography", mapOf("style" to style))).get().build())
    suspend fun actor(name: String, days: Int): ActorProfile = get("/actors/profile", mapOf("name" to name, "days" to days.toString()))
    suspend fun actorInsights(name: String, days: Int): ActorInsights = get("/actors/insights", mapOf("name" to name, "days" to days.toString()))
    suspend fun insightTopics(days: Int, category: String?): AttentionMap =
        get("/insights/topics", buildMap { put("days", days.toString()); category?.let { put("category", it) } })
    suspend fun actorRelations(name: String, days: Int): ActorRelations = get("/actors/relations", mapOf("name" to name, "days" to days.toString()))
    suspend fun startActorRelations(name: String, days: Int, override: Boolean, level: String, refresh: Boolean) {
        call(Request.Builder().url(url("/actors/relations", mapOf("name" to name, "days" to days.toString(), "override_budget" to override.toString(),
            "level" to level, "refresh" to refresh.toString())))
            .post(ByteArray(0).toRequestBody()).build())
    }
    suspend fun insightsAi(): InsightsAiSettings = get("/settings/insights")
    suspend fun setInsightsAi(enabled: Boolean): InsightsAiSettings = put("/settings/insights", InsightsAiIn(enabled))
    suspend fun runNormalize() {
        call(Request.Builder().url(url("/insights/normalize")).post(ByteArray(0).toRequestBody()).build())
    }
    suspend fun globalNetwork(days: Int): GlobalNetRaw = get("/insights/network", mapOf("days" to days.toString()))
    suspend fun actorSuggest(q: String): List<ActorSuggestion> = get("/actors", mapOf("q" to q))
    suspend fun insightNames(days: Int, persons: Boolean): AttentionMap =
        get("/insights/names", mapOf("days" to days.toString(), "persons" to persons.toString()))
    suspend fun verify(kind: String, analysisId: Long, overrideBudget: Boolean = false) =
        call(Request.Builder().url(url("/verify/$kind/$analysisId", mapOf("override_budget" to overrideBudget.toString()))).post(ByteArray(0).toRequestBody()).build())
    /** Belegprüfung einer Prüfantwort im Chat (erneut) anstoßen. */
    suspend fun verifyChatMessage(messageId: Long, overrideBudget: Boolean) =
        call(Request.Builder().url(url("/chat/messages/$messageId/verify", mapOf("override_budget" to overrideBudget.toString()))).post(ByteArray(0).toRequestBody()).build())
    suspend fun verifyStats(days: Int): VerifyStats = get("/verify/stats", mapOf("days" to days.toString()))
    suspend fun studies(q: String?, offset: Int): StudyPage = get("/studies", mapOf("q" to q?.ifBlank { null }, "offset" to offset.toString()))
    suspend fun study(id: Long): StudyDetail = get("/studies/$id")

    /** PDF-Export herunterladen → (Dateiname, Inhalt). */
    suspend fun downloadPdf(path: String): Pair<String, ByteArray> = withContext(Dispatchers.IO) {
        client.newCall(Request.Builder().url(url(path)).header("Authorization", "Bearer $token").build()).execute().use { r ->
            val body = r.body.bytes()
            if (!r.isSuccessful) throw ApiException(r.code, errorMessage(r.code, body.decodeToString()))
            val name = Regex("filename=\"([^\"]+)\"").find(r.header("Content-Disposition") ?: "")?.groupValues?.get(1) ?: "Parallax.pdf"
            name to body
        }
    }
    /** Große Datei (z. B. Video) direkt in eine Datei streamen, ohne sie ganz in den Speicher zu laden. */
    suspend fun downloadToFile(path: String, dest: java.io.File) = withContext(Dispatchers.IO) {
        client.newCall(Request.Builder().url(url(path)).header("Authorization", "Bearer $token").build()).execute().use { r ->
            if (!r.isSuccessful) throw ApiException(r.code, errorMessage(r.code, r.body.string()))
            val tmp = java.io.File(dest.path + ".part")
            tmp.outputStream().use { out -> r.body.byteStream().copyTo(out) }
            if (!tmp.renameTo(dest)) throw IOException("Datei konnte nicht gespeichert werden")
        }
    }
    suspend fun progress(purpose: String, refId: Long): LlmProgress? =
        get("/llm/progress", mapOf("purpose" to purpose, "ref_id" to refId.toString()))
    suspend fun usage(): Usage = get("/usage")
    suspend fun topicDepths(): List<TopicDepth> = get("/topics/depths")
    suspend fun topics(): List<TopicSummary> = get("/topics")
    suspend fun topic(id: Long): TopicDetail = get("/topics/$id")
    suspend fun topicPreview(r: TopicRequest): TopicPreview = post("/topics/preview", r)
    suspend fun createTopic(r: TopicCreateRequest): TopicCreated = post("/topics", r)
    suspend fun suggestions(): List<Suggestion> = get("/topics/suggestions")
    suspend fun storyPreview(id: Long, maxArticles: Int? = null): StoryPreview =
        get("/stories/$id/analyze/preview", mapOf("max_articles" to maxArticles?.toString()))

    private suspend inline fun <reified B, reified T> post(path: String, body: B, slow: Boolean = false): T {
        val json = ApiJson.encodeToString(body).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url(path)).post(json).build(), slow))
    }

    private suspend fun send(method: String, path: String) {
        call(Request.Builder().url(url(path)).method(method, if (method == "DELETE") null else ByteArray(0).toRequestBody()).build())
    }

    suspend fun favorites(): List<Favorite> = get("/favorites")
    suspend fun addFavorite(f: FavoriteIn): Favorite = post("/favorites", f)
    suspend fun updateFavorite(id: Long, u: FavoriteUpdate): Favorite {
        val json = ApiJson.encodeToString(u).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/favorites/$id")).patch(json).build()))
    }
    suspend fun deleteFavorite(id: Long) = send("DELETE", "/favorites/$id")
    suspend fun saveStory(id: Long) = send("PUT", "/saved/$id")
    suspend fun unsaveStory(id: Long) = send("DELETE", "/saved/$id")
    suspend fun analyses(kind: String, before: String? = null): AnalysisPage = get("/analyses", mapOf("kind" to kind, "before" to before))
    suspend fun usageHistory(paidOnly: Boolean, beforeId: Long? = null): UsageHistory =
        get("/usage/history", mapOf("paid_only" to paidOnly.toString(), "before_id" to beforeId?.toString()))

    suspend fun analyze(storyId: Long, model: String, overrideBudget: Boolean, maxArticles: Int? = null): AnalyzeResult {
        val u = url("/stories/$storyId/analyze", mapOf("model" to model, "override_budget" to overrideBudget.toString(), "max_articles" to maxArticles?.toString()))
        return ApiJson.decodeFromString(call(Request.Builder().url(u).post(ByteArray(0).toRequestBody()).build()))
    }

    // ---------- Dossiers ----------
    suspend fun dossiers(): List<Dossier> = get("/dossiers")
    suspend fun dossier(id: Long, version: Int? = null): DossierDetail = get("/dossiers/$id", mapOf("version" to version?.toString()))
    suspend fun createDossier(d: DossierIn): Dossier = post("/dossiers", d)
    suspend fun updateDossierDef(id: Long, d: DossierIn): Dossier = patch("/dossiers/$id", d)
    suspend fun deleteDossier(id: Long) = send("DELETE", "/dossiers/$id")
    suspend fun testMatch(m: MatchTest): MatchResult = post("/dossiers/test-match", m)
    suspend fun ticker(id: Long, before: String? = null): TickerPage = get("/dossiers/$id/ticker", mapOf("before" to before))
    suspend fun dossierPreview(id: Long): DossierPreview = get("/dossiers/$id/update/preview")
    suspend fun startDossierUpdate(id: Long, r: DossierUpdateRequest): Map<String, String> = post("/dossiers/$id/update", r)

    // ---------- System ----------
    suspend fun systemStatus(): SystemStatus = get("/system/status")
    suspend fun saveSystemSettings(v: SystemSettings): SystemSettings {
        val json = ApiJson.encodeToString(v).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/system")).put(json).build()))
    }
    suspend fun backupNow() = send("POST", "/system/backup")
    suspend fun retentionNow(): RetentionResult =
        ApiJson.decodeFromString(call(Request.Builder().url(url("/system/retention")).post(ByteArray(0).toRequestBody()).build()))
    suspend fun notifications(since: String?): Notifications = get("/notifications", mapOf("since" to since))
    suspend fun setDossierNotify(id: Long, on: Boolean) {
        val json = ApiJson.encodeToString(NotifyIn(on)).toRequestBody("application/json".toMediaType())
        call(Request.Builder().url(url("/dossiers/$id/notify")).put(json).build())
    }
    suspend fun uploadSourceLogin(id: Int, txt: String): Source =
        ApiJson.decodeFromString(call(Request.Builder().url(url("/sources/$id/login")).put(txt.toRequestBody("text/plain".toMediaType())).build()))
    suspend fun deleteSourceLogin(id: Int): Source =
        ApiJson.decodeFromString(call(Request.Builder().url(url("/sources/$id/login")).delete().build()))

    // ---------- Vorlesen & Briefings ----------
    suspend fun speech(kind: String, id: Long): SpeechDoc = get("/speech/$kind/$id")
    suspend fun speechText(t: SpeechTextIn): SpeechDoc = post("/speech/text", t)
    suspend fun briefings(limit: Int = 30): List<BriefingSummary> = get("/briefings", mapOf("limit" to limit.toString()))
    suspend fun briefing(id: Long): BriefingDetail = get("/briefings/$id")
    suspend fun briefingHeard(id: Long) = send("POST", "/briefings/$id/heard")
    suspend fun deleteBriefing(id: Long) = send("DELETE", "/briefings/$id")
    suspend fun retryBriefing(id: Long, overrideBudget: Boolean) =
        call(Request.Builder().url(url("/briefings/$id/retry", mapOf("override_budget" to overrideBudget.toString()))).post(ByteArray(0).toRequestBody()).build())
    suspend fun briefingPreview(p: BriefingPeriod): BriefingPreview = post("/briefings/preview", p)
    suspend fun createBriefing(c: BriefingCreate): BriefingSummary = post("/briefings", c)
    suspend fun briefingConfig(): BriefingConfig = get("/settings/briefings")
    suspend fun saveBriefingSettings(b: BriefingSettings): BriefingConfig {
        val json = ApiJson.encodeToString(b).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/briefings")).put(json).build()))
    }

    // ---------- Recherche-Assistent ----------
    suspend fun chatSessions(): List<ChatSession> = get("/chat/sessions")
    suspend fun createChat(r: ChatSessionIn): ChatSession = post("/chat/sessions", r)
    suspend fun chat(id: Long): ChatDetail = get("/chat/sessions/$id")
    suspend fun deleteChat(id: Long) = send("DELETE", "/chat/sessions/$id")
    suspend fun chatSettings(): ChatSettings = get("/settings/chat")
    suspend fun saveChatSettings(u: ChatSettingsUpdate): ChatSettings {
        val json = ApiJson.encodeToString(u).toRequestBody("application/json".toMediaType())
        return ApiJson.decodeFromString(call(Request.Builder().url(url("/settings/chat")).put(json).build()))
    }

    private fun ssePost(path: String, body: String): kotlinx.coroutines.flow.Flow<Pair<String, String>> =
        sseLines(client, Request.Builder().url(url(path)).post(body.toRequestBody("application/json".toMediaType()))
            .header("Authorization", "Bearer $token").header("Accept", "text/event-stream").build())

    /** Frage stellen: Antwort als SSE-Ereignisse (text, thinking, tool, confirm, attachment, waiting, done, error). */
    fun chatAsk(sessionId: Long, text: String, depth: String) = ssePost("/chat/sessions/$sessionId/messages", ApiJson.encodeToString(ChatAsk(text, depth)))
    fun chatDecide(actionId: Long, d: ChatDecision) = ssePost("/chat/actions/$actionId", ApiJson.encodeToString(d))
    /** Abgebrochene Antwort fortsetzen (z. B. nach „Tagesbudget erreicht“, mit bestätigtem Überschreiten). */
    fun chatContinue(sessionId: Long, overrideBudget: Boolean) = ssePost("/chat/sessions/$sessionId/continue", ApiJson.encodeToString(ChatContinue(overrideBudget)))

    /** Live-Ticker (SSE): neue Einträge eines Dossiers. */
    fun tickerStream(dossierId: Long): kotlinx.coroutines.flow.Flow<TickerItem> =
        sseLines(client, Request.Builder().url(url("/stream/ticker", mapOf("dossier_id" to dossierId.toString()))).header("Authorization", "Bearer $token").header("Accept", "text/event-stream").build())
            .let { f -> kotlinx.coroutines.flow.flow { f.collect { (ev, data) -> if (ev == "ticker") runCatching { ApiJson.decodeFromString<TickerItem>(data) }.getOrNull()?.let { emit(it) } } } }
}

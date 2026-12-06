package net.jandev.parallax.audio

import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import net.jandev.parallax.data.SpeechDoc
import java.util.Locale

/**
 * Vorlesen über die Android-Sprachausgabe (kostenlos, offline möglich).
 *
 * Satzweise Warteschlange (der aktuelle Satz wird in der App hervorgehoben), Fortsetzen an der gemerkten Stelle,
 * Tempo/Stimme einstellbar. Wiedergabe im Hintergrund und Steuerung über Sperrbildschirm/Kopfhörer übernimmt
 * [TtsService] (Vordergrunddienst mit MediaSession).
 */
object Tts {
    data class State(
        val doc: SpeechDoc? = null,
        val index: Int = 0,
        val playing: Boolean = false,
        val ready: Boolean = false,
        val rate: Float = 1f,
        val voice: String? = null,
        val error: String? = null,
    ) {
        val sentences: List<Pair<Int, String>> get() = doc?.sections?.flatMapIndexed { si, s -> s.sentences.map { si to it } }.orEmpty()
        val total get() = doc?.sections?.sumOf { it.sentences.size } ?: 0
        val sectionIndex get() = sentences.getOrNull(index)?.first ?: 0
    }

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state.asStateFlow()

    private lateinit var app: Context
    private var tts: TextToSpeech? = null
    private var flat: List<String> = emptyList()
    private var queuedUpTo = -1
    private var focus: AudioFocusRequest? = null
    /** Wird beim Erreichen des Endes aufgerufen (z. B. Briefing als gehört markieren). */
    var onFinished: ((SpeechDoc) -> Unit)? = null

    private val prefs get() = app.getSharedPreferences("tts", Context.MODE_PRIVATE)
    private fun key(d: SpeechDoc) = "pos:${d.kind}:${d.refId ?: d.title.hashCode()}"

    fun init(ctx: Context) {
        if (tts != null) return
        app = ctx.applicationContext
        _state.update { it.copy(rate = prefs.getFloat("rate", 1f), voice = prefs.getString("voice", null)) }
        tts = TextToSpeech(app) { status ->
            val t = tts ?: return@TextToSpeech
            if (status != TextToSpeech.SUCCESS) {
                _state.update { it.copy(error = "Sprachausgabe nicht verfügbar") }
                return@TextToSpeech
            }
            t.language = Locale.GERMANY
            t.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            _state.value.voice?.let { v -> t.voices?.firstOrNull { it.name == v }?.let { t.voice = it } }
            t.setSpeechRate(_state.value.rate)
            t.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(id: String) {
                    val i = id.removePrefix("u").toIntOrNull() ?: return
                    _state.update { it.copy(index = i) }
                    _state.value.doc?.let { prefs.edit().putInt(key(it), i).apply() }
                    if (_state.value.playing) enqueue(i + 2)
                }

                override fun onDone(id: String) {
                    val i = id.removePrefix("u").toIntOrNull() ?: return
                    if (i >= flat.size - 1 && _state.value.playing) finish()
                }

                @Deprecated("Deprecated in Java")
                override fun onError(id: String) {}
                override fun onError(id: String, code: Int) {
                    _state.update { it.copy(error = "Fehler der Sprachausgabe ($code)") }
                }
            })
            _state.update { it.copy(ready = true) }
            if (_state.value.playing) speakFrom(_state.value.index)
        }
    }

    /** Deutsche Stimmen (lokal installiert zuerst). */
    fun voices(): List<Voice> = tts?.voices.orEmpty()
        .filter { it.locale.language == "de" }
        .sortedWith(compareBy({ it.isNetworkConnectionRequired }, { it.name }))

    fun load(ctx: Context, doc: SpeechDoc, autoplay: Boolean = true, fromStart: Boolean = false) {
        init(ctx)
        stopSpeaking()
        flat = doc.sections.flatMap { it.sentences }
        val saved = if (fromStart) 0 else prefs.getInt(key(doc), 0)
        val start = if (saved in 0 until flat.size - 1) saved else 0
        _state.update { it.copy(doc = doc, index = start, playing = false, error = null) }
        if (autoplay) play()
    }

    fun play() {
        val st = _state.value
        if (st.doc == null || flat.isEmpty()) return
        if (!requestFocus()) return
        _state.update { it.copy(playing = true) }
        startService()
        if (st.ready) speakFrom(if (st.index >= flat.size) 0 else st.index)
    }

    fun pause() {
        _state.update { it.copy(playing = false) }
        stopSpeaking()
    }

    fun toggle() = if (_state.value.playing) pause() else play()

    fun seek(i: Int) {
        val idx = i.coerceIn(0, (flat.size - 1).coerceAtLeast(0))
        _state.update { it.copy(index = idx) }
        _state.value.doc?.let { prefs.edit().putInt(key(it), idx).apply() }
        if (_state.value.playing) speakFrom(idx)
    }

    fun next() = seek(_state.value.index + 1)
    fun prev() = seek(_state.value.index - 1)

    /** Zum Anfang des nächsten/vorigen Abschnitts (vorher: erst an den Anfang des aktuellen, wenn mitten drin). */
    fun nextSection() {
        val st = _state.value
        val starts = sectionStarts(st)
        starts.firstOrNull { it > st.index }?.let { seek(it) }
    }

    fun prevSection() {
        val st = _state.value
        val starts = sectionStarts(st)
        val cur = starts.lastOrNull { it <= st.index } ?: 0
        seek(if (st.index - cur > 1) cur else starts.lastOrNull { it < cur } ?: 0)
    }

    fun seekSection(section: Int) = sectionStarts(_state.value).getOrNull(section)?.let { seek(it) }

    private fun sectionStarts(st: State): List<Int> {
        val out = mutableListOf<Int>()
        var n = 0
        st.doc?.sections?.forEach { out += n; n += it.sentences.size }
        return out
    }

    fun setRate(r: Float) {
        _state.update { it.copy(rate = r) }
        prefs.edit().putFloat("rate", r).apply()
        tts?.setSpeechRate(r)
        if (_state.value.playing) speakFrom(_state.value.index)
    }

    fun setVoice(name: String) {
        _state.update { it.copy(voice = name) }
        prefs.edit().putString("voice", name).apply()
        tts?.voices?.firstOrNull { it.name == name }?.let { tts?.voice = it }
        if (_state.value.playing) speakFrom(_state.value.index)
    }

    /** Wiedergabe beenden und Player schließen. */
    fun close() {
        pause()
        _state.update { it.copy(doc = null, index = 0) }
        abandonFocus()
        app.stopService(Intent(app, TtsService::class.java))
    }

    private fun finish() {
        val d = _state.value.doc
        _state.update { it.copy(playing = false, index = 0) }
        d?.let { prefs.edit().remove(key(it)).apply(); onFinished?.invoke(it) }
        abandonFocus()
    }

    private fun speakFrom(i: Int) {
        val t = tts ?: return
        t.stop()
        queuedUpTo = i - 1
        enqueue(i + 1)
    }

    /** Sätze bis einschließlich [upTo] in die Warteschlange (2 Sätze Vorlauf gegen Pausen zwischen Sätzen). */
    @Synchronized
    private fun enqueue(upTo: Int) {
        val t = tts ?: return
        while (queuedUpTo < upTo && queuedUpTo + 1 < flat.size) {
            queuedUpTo++
            t.speak(flat[queuedUpTo], TextToSpeech.QUEUE_ADD, Bundle(), "u$queuedUpTo")
        }
    }

    private fun stopSpeaking() {
        tts?.stop()
        queuedUpTo = -1
    }

    private fun startService() {
        val i = Intent(app, TtsService::class.java)
        androidx.core.content.ContextCompat.startForegroundService(app, i)
    }

    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        when (change) {
            AudioManager.AUDIOFOCUS_LOSS, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> pause()
        }
    }

    private fun requestFocus(): Boolean {
        val am = app.getSystemService(AudioManager::class.java)
        val req = focus ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setOnAudioFocusChangeListener(focusListener)
            .build().also { focus = it }
        return am.requestAudioFocus(req) != AudioManager.AUDIOFOCUS_REQUEST_FAILED
    }

    private fun abandonFocus() {
        focus?.let { app.getSystemService(AudioManager::class.java).abandonAudioFocusRequest(it) }
    }
}

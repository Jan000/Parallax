package net.jandev.parallax.audio

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.media.AudioManager
import android.os.IBinder
import android.support.v4.media.MediaMetadataCompat
import android.support.v4.media.session.MediaSessionCompat
import android.support.v4.media.session.PlaybackStateCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import net.jandev.parallax.MainActivity
import net.jandev.parallax.R

/** Vordergrunddienst fürs Vorlesen: Benachrichtigung mit Steuerung, MediaSession (Sperrbildschirm, Kopfhörertasten). */
class TtsService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private lateinit var session: MediaSessionCompat
    private var foreground = false
    private var silent: android.media.AudioTrack? = null

    /**
     * Stille Endlosschleife im eigenen Prozess, solange vorgelesen wird: Die Sprachausgabe spielt im Prozess der
     * TTS-App, Android leitet Kopfhörer-/Medientasten aber nur an Sitzungen von Apps weiter, die selbst Audio abspielen.
     */
    private fun silence(on: Boolean) {
        if (on && silent == null) {
            val rate = 8000
            val buf = ShortArray(rate)  // 1 s Stille
            silent = runCatching {
                android.media.AudioTrack.Builder()
                    .setAudioAttributes(android.media.AudioAttributes.Builder().setUsage(android.media.AudioAttributes.USAGE_MEDIA)
                        .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setAudioFormat(android.media.AudioFormat.Builder().setEncoding(android.media.AudioFormat.ENCODING_PCM_16BIT).setSampleRate(rate)
                        .setChannelMask(android.media.AudioFormat.CHANNEL_OUT_MONO).build())
                    .setTransferMode(android.media.AudioTrack.MODE_STATIC)
                    .setBufferSizeInBytes(buf.size * 2)
                    .build().apply {
                        write(buf, 0, buf.size)
                        setLoopPoints(0, buf.size, -1)
                        play()
                    }
            }.getOrNull()
        } else if (!on) {
            silent?.let { runCatching { it.stop(); it.release() } }
            silent = null
        }
    }

    private val noisy = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) { Tts.pause() }  // Kopfhörer abgezogen
    }

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Vorlesen", NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        session = MediaSessionCompat(this, "parallax-tts").apply {
            setCallback(object : MediaSessionCompat.Callback() {
                override fun onPlay() = Tts.play()
                override fun onPause() = Tts.pause()
                override fun onStop() = Tts.close()
                override fun onSkipToNext() = Tts.nextSection()
                override fun onSkipToPrevious() = Tts.prevSection()
                override fun onFastForward() = Tts.next()
                override fun onRewind() = Tts.prev()
            })
            isActive = true
        }
        ContextCompat.registerReceiver(this, noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY), ContextCompat.RECEIVER_NOT_EXPORTED)
        scope.launch {
            Tts.state.map { Triple(it.doc, it.playing, it.sectionIndex) }.distinctUntilChanged().collect { (doc, playing, sec) ->
                if (doc == null) { stopSelf(); return@collect }
                update(doc.title, doc.sections.getOrNull(sec)?.heading, playing)
                silence(playing)
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            A_TOGGLE -> Tts.toggle()
            A_NEXT -> Tts.nextSection()
            A_PREV -> Tts.prevSection()
            A_STOP -> Tts.close()
        }
        // startForegroundService verlangt zeitnah startForeground – auch wenn sich der Zustand noch nicht geändert hat
        if (!foreground) Tts.state.value.doc?.let { update(it.title, null, Tts.state.value.playing) } ?: run { placeholder() }
        return START_NOT_STICKY
    }

    private fun placeholder() {
        start(NotificationCompat.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_stat_listen).setContentTitle("Vorlesen").build())
        stopSelf()
    }

    private fun action(icon: Int, title: String, a: String, code: Int) =
        NotificationCompat.Action(icon, title, PendingIntent.getService(this, code, Intent(this, TtsService::class.java).setAction(a), PendingIntent.FLAG_IMMUTABLE))

    private fun update(title: String, heading: String?, playing: Boolean) {
        session.setMetadata(
            MediaMetadataCompat.Builder()
                .putString(MediaMetadataCompat.METADATA_KEY_TITLE, title)
                .putString(MediaMetadataCompat.METADATA_KEY_ARTIST, heading ?: "Parallax")
                .build(),
        )
        session.setPlaybackState(
            PlaybackStateCompat.Builder()
                .setActions(PlaybackStateCompat.ACTION_PLAY or PlaybackStateCompat.ACTION_PAUSE or PlaybackStateCompat.ACTION_PLAY_PAUSE or
                    PlaybackStateCompat.ACTION_SKIP_TO_NEXT or PlaybackStateCompat.ACTION_SKIP_TO_PREVIOUS or PlaybackStateCompat.ACTION_STOP or
                    PlaybackStateCompat.ACTION_FAST_FORWARD or PlaybackStateCompat.ACTION_REWIND)
                .setState(if (playing) PlaybackStateCompat.STATE_PLAYING else PlaybackStateCompat.STATE_PAUSED, PlaybackStateCompat.PLAYBACK_POSITION_UNKNOWN, 1f)
                .build(),
        )
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, "player")
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_listen)
            .setContentTitle(title)
            .setContentText(heading ?: "Parallax liest vor")
            .setContentIntent(open)
            .setOngoing(playing)
            .setSilent(true)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .addAction(action(android.R.drawable.ic_media_previous, "Zurück", A_PREV, 1))
            .addAction(if (playing) action(android.R.drawable.ic_media_pause, "Pause", A_TOGGLE, 2) else action(android.R.drawable.ic_media_play, "Weiter", A_TOGGLE, 2))
            .addAction(action(android.R.drawable.ic_media_next, "Nächster Abschnitt", A_NEXT, 3))
            .addAction(action(android.R.drawable.ic_menu_close_clear_cancel, "Beenden", A_STOP, 4))
            .setStyle(androidx.media.app.NotificationCompat.MediaStyle().setMediaSession(session.sessionToken).setShowActionsInCompactView(0, 1, 2))
            .build()
        start(n)
    }

    private fun start(n: Notification) {
        ServiceCompat.startForeground(this, ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
        foreground = true
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        scope.cancel()
        silence(false)
        runCatching { unregisterReceiver(noisy) }
        session.isActive = false
        session.release()
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    companion object {
        const val CHANNEL = "tts"
        const val ID = 42
        const val A_TOGGLE = "toggle"
        const val A_NEXT = "next"
        const val A_PREV = "prev"
        const val A_STOP = "stop"
    }
}

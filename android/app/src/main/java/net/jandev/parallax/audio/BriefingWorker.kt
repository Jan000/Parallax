package net.jandev.parallax.audio

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.flow.first
import net.jandev.parallax.MainActivity
import net.jandev.parallax.R
import net.jandev.parallax.data.Api
import net.jandev.parallax.data.Prefs
import java.util.concurrent.TimeUnit

/** Prüft alle 30 Minuten auf Neues (fertige Briefings, neue Stände von Dossiers mit Benachrichtigung) und meldet es. */
class BriefingWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val cfg = Prefs(applicationContext).server.first()
        if (!cfg.isComplete) return Result.success()
        val sp = applicationContext.getSharedPreferences("briefings", Context.MODE_PRIVATE)
        val since = sp.getString("since", null)
        val res = runCatching { Api(cfg.url, cfg.token).notifications(since) }.getOrElse { return Result.retry() }
        sp.edit().putString("since", res.now).apply()
        if (since == null) return Result.success()  // erster Lauf: nichts Altes melden
        res.items.forEach { n ->
            when (n.type) {
                "briefing" -> notify(applicationContext, n.id, n.title, n.text, "briefing")
                "dossier" -> notify(applicationContext, n.id, n.title, n.text, "dossier")
                "creator" -> notify(applicationContext, n.id, n.title, n.text, "creator")
            }
        }
        return Result.success()
    }

    companion object {
        const val CHANNEL = "briefings"

        fun schedule(ctx: Context) {
            val req = PeriodicWorkRequestBuilder<BriefingWorker>(30, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork("briefing-check", ExistingPeriodicWorkPolicy.KEEP, req)
        }

        fun notify(ctx: Context, id: Long, title: String, text: String, open: String) {
            if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
            val nm = ctx.getSystemService(NotificationManager::class.java)
            val channel = when (open) { "dossier" -> "dossiers"; "creator" -> "videos"; else -> CHANNEL }
            val channelName = when (open) { "dossier" -> "Dossier-Updates"; "creator" -> "Hinweise zu eigenen Videos"; else -> "Audio-Briefings" }
            nm.createNotificationChannel(NotificationChannel(channel, channelName, NotificationManager.IMPORTANCE_DEFAULT))
            val pi = PendingIntent.getActivity(
                ctx, (when (open) { "dossier" -> 50000; "creator" -> 70000; else -> 0 }) + id.toInt(),
                Intent(ctx, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, open).putExtra(MainActivity.EXTRA_ID, id)
                    .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val n = NotificationCompat.Builder(ctx, channel)
                .setSmallIcon(R.drawable.ic_stat_listen)
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setContentIntent(pi)
                .setAutoCancel(true)
                .build()
            NotificationManagerCompat.from(ctx).notify((when (open) { "dossier" -> 3000; "creator" -> 5000; else -> 1000 }) + (id % 1000).toInt(), n)
        }
    }
}

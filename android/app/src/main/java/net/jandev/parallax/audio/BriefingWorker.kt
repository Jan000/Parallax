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

/** Prüft alle 30 Minuten, ob ein neues Briefing fertig ist, und meldet „Dein Briefing ist bereit“. */
class BriefingWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val cfg = Prefs(applicationContext).server.first()
        if (!cfg.isComplete) return Result.success()
        val latest = runCatching { Api(cfg.url, cfg.token).briefings(limit = 1) }.getOrElse { return Result.retry() }.firstOrNull()
            ?: return Result.success()
        val sp = applicationContext.getSharedPreferences("briefings", Context.MODE_PRIVATE)
        val last = sp.getLong("notified", -1L)
        if (last == -1L) { sp.edit().putLong("notified", latest.id).apply(); return Result.success() }  // erster Lauf: nichts Altes melden
        if (latest.status != "done" || latest.heard || latest.id <= last) return Result.success()
        sp.edit().putLong("notified", latest.id).apply()
        notify(applicationContext, latest.id, latest.title ?: "Neues Briefing", latest.minutes)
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

        fun notify(ctx: Context, id: Long, title: String, minutes: Int) {
            if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
            val nm = ctx.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CHANNEL, "Audio-Briefings", NotificationManager.IMPORTANCE_DEFAULT))
            val open = PendingIntent.getActivity(
                ctx, id.toInt(),
                Intent(ctx, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, "briefing").putExtra(MainActivity.EXTRA_ID, id)
                    .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val n = NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_listen)
                .setContentTitle("Dein Briefing ist bereit")
                .setContentText("$title · ca. $minutes Min.")
                .setContentIntent(open)
                .setAutoCancel(true)
                .build()
            NotificationManagerCompat.from(ctx).notify(1000 + (id % 1000).toInt(), n)
        }
    }
}

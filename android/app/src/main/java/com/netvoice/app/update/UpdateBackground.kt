package com.netvoice.app.update

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequest
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import com.netvoice.app.MainActivity
import java.util.concurrent.TimeUnit

/** Enqueue/cancel seam so the unique-work policy can be tested without a device. */
internal interface PeriodicWork {
    fun enqueue(name: String, policy: ExistingPeriodicWorkPolicy, request: PeriodicWorkRequest)
    fun cancel(name: String)
}

internal class WorkManagerPeriodicWork(private val context: Context) : PeriodicWork {
    override fun enqueue(name: String, policy: ExistingPeriodicWorkPolicy, request: PeriodicWorkRequest) {
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(name, policy, request)
    }

    override fun cancel(name: String) {
        WorkManager.getInstance(context).cancelUniqueWork(name)
    }
}

/**
 * One unique periodic check (Android's 15-minute minimum), only when a network is connected. Android may defer
 * it further for Doze, App Standby buckets and battery saver, so notifications are not instantaneous.
 */
internal object UpdateScheduler {
    const val UNIQUE_WORK_NAME = "netvoice-update-check"
    const val INTERVAL_MINUTES = 15L
    const val BACKOFF_MINUTES = 15L

    /** UPDATE keeps the existing schedule (no reset of the period on every app start) and never duplicates it. */
    val POLICY = ExistingPeriodicWorkPolicy.UPDATE

    fun request(): PeriodicWorkRequest =
        PeriodicWorkRequest.Builder(UpdateWorker::class.java, INTERVAL_MINUTES, TimeUnit.MINUTES)
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, BACKOFF_MINUTES, TimeUnit.MINUTES)
            .setInitialDelay(INTERVAL_MINUTES, TimeUnit.MINUTES)
            .addTag(UNIQUE_WORK_NAME)
            .build()

    fun apply(work: PeriodicWork, enabled: Boolean) {
        if (enabled) work.enqueue(UNIQUE_WORK_NAME, POLICY, request()) else work.cancel(UNIQUE_WORK_NAME)
    }
}

/** Background check. Independent of the LAN client: it never connects to or needs the NetVoice server. */
class UpdateWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        // WorkManager reports the network that satisfied the constraint only on API 28+; below that the updater
        // chooses a validated internet network itself (UpdateNetwork).
        val satisfiedBy = if (Build.VERSION.SDK_INT >= 28) network else null
        val retry = UpdateManager.get(applicationContext).runBackgroundCheck(satisfiedBy)
        return if (retry && runAttemptCount < MAX_RETRIES) Result.retry() else Result.success()
    }

    private companion object {
        const val MAX_RETRIES = 3
    }
}

/** Update notifications use their own channel and id, separate from Background Listening and invitations. */
internal object UpdateNotifier {
    const val CHANNEL_ID = "netvoice_updates"
    const val NOTIFICATION_ID = 41
    const val ACTION_OPEN_UPDATES = "com.netvoice.app.OPEN_UPDATES"
    const val EXTRA_START_DOWNLOAD = "start_update_download"
    const val ACTION_REMIND_LATER = "com.netvoice.app.UPDATE_REMIND_LATER"
    const val EXTRA_VERSION_CODE = "version_code"

    fun ensureChannel(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "App updates", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "New NetVoice versions published on the official release page"
            },
        )
    }

    fun permitted(context: Context): Boolean {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return false
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            return false
        }
        // The user can also switch off only the "App updates" channel in Android settings.
        val channel = manager.getNotificationChannel(CHANNEL_ID)
        return manager.areNotificationsEnabled() && channel?.importance != NotificationManager.IMPORTANCE_NONE
    }

    @SuppressLint("MissingPermission") // Checked by permitted() before posting.
    fun show(context: Context, metadata: VersionMetadata): Boolean {
        if (!permitted(context)) return false
        ensureChannel(context)
        val open = Intent(context, MainActivity::class.java)
            .setAction(ACTION_OPEN_UPDATES)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        val updateNow = PendingIntent.getActivity(
            context, 1, Intent(open).putExtra(EXTRA_START_DOWNLOAD, true), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val view = PendingIntent.getActivity(context, 2, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val later = PendingIntent.getBroadcast(
            context, 3,
            Intent(context, UpdateActionReceiver::class.java)
                .setAction(ACTION_REMIND_LATER)
                .setData(Uri.parse("netvoice://update/${metadata.versionCode}"))
                .putExtra(EXTRA_VERSION_CODE, metadata.versionCode),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val notification = Notification.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle("NetVoice Update Available")
            .setContentText("NetVoice ${metadata.versionName} is now available.")
            .setStyle(
                Notification.BigTextStyle().bigText(
                    "NetVoice ${metadata.versionName} is now available. It is verified before installation, " +
                        "and installing may briefly disconnect NetVoice.",
                ),
            )
            .setContentIntent(view)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .addAction(Notification.Action.Builder(null as Icon?, "Update Now", updateNow).build())
            .addAction(Notification.Action.Builder(null as Icon?, "Remind Me Later", later).build())
            .build()
        context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
        return true
    }

    fun cancel(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
    }
}

/** "Remind Me Later" from the notification. Not exported: only this app's PendingIntent can reach it. */
class UpdateActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != UpdateNotifier.ACTION_REMIND_LATER) return
        val versionCode = intent.getLongExtra(UpdateNotifier.EXTRA_VERSION_CODE, 0)
        if (versionCode > 0) UpdateManager.get(context).remindLater(versionCode)
    }
}

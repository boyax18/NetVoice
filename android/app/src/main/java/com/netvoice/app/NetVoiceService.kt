package com.netvoice.app

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log

/** Keeps the existing LAN controller alive while the user is listening away from the activity. */
class NetVoiceService : Service() {
    private lateinit var client: NetVoiceClient
    private lateinit var notifications: NotificationManager
    private var token: String? = null
    private var currentStatus: ListeningStatus? = null
    private var currentInvitation: ListeningInvitation? = null
    private lateinit var cpu: ListeningCpuHold

    @SuppressLint("WakelockTimeout") // Held for the listening session; released in onDestroy and stopActive.
    override fun onCreate() {
        super.onCreate()
        client = NetVoiceClient.get(this)
        val wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "NetVoice:BackgroundListening")
            .apply { setReferenceCounted(false) }
        cpu = ListeningCpuHold(acquire = wakeLock::acquire, release = wakeLock::release)
        notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(STATUS_CHANNEL, "Background Listening", NotificationManager.IMPORTANCE_LOW),
        )
        notifications.createNotificationChannel(
            NotificationChannel(INVITATION_CHANNEL, "Private call invitations", NotificationManager.IMPORTANCE_HIGH),
        )
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val requested = intent?.getStringExtra(TOKEN)
        if (requested == null) {
            stopSelf(startId)
            return START_NOT_STICKY
        }
        if (token == requested) return START_NOT_STICKY
        token = requested
        val status = ListeningStatus.from(client.latest)
        val notification = status.notification()
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(STATUS_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
            } else {
                startForeground(STATUS_ID, notification)
            }
        } catch (e: RuntimeException) {
            Log.w("NetVoiceService", "Could not promote Background Listening", e)
            client.listeningServiceFailed(requested)
            stopSelf(startId)
            return START_NOT_STICKY
        }
        currentStatus = status
        currentInvitation = null
        active = this
        if (client.attachListeningService(requested, ::onState)) cpu.hold() else stopSelf(startId)
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        cpu.drop()
        if (active === this) active = null
        notifications.cancel(INVITATION_ID)
        stopForeground(STOP_FOREGROUND_REMOVE)
        token?.let(client::listeningServiceEnded)
        super.onDestroy()
    }

    @SuppressLint("MissingPermission") // The OS suppresses drawer notifications if permission is denied.
    private fun onState(state: UiState) {
        val status = ListeningStatus.from(state)
        if (status != currentStatus) {
            currentStatus = status
            notifications.notify(STATUS_ID, status.notification())
        }
        val now = SystemClock.elapsedRealtime()
        val invitation = ListeningInvitation.from(state, now)
        if (invitation == currentInvitation) return
        currentInvitation = invitation
        if (invitation == null) {
            notifications.cancel(INVITATION_ID)
        } else {
            notifications.notify(INVITATION_ID, invitation.notification(now))
        }
    }

    private fun ListeningStatus.notification(): Notification =
        Notification.Builder(this@NetVoiceService, STATUS_CHANNEL)
            .setSmallIcon(android.R.drawable.ic_lock_silent_mode_off)
            .setContentTitle("NetVoice · $connection")
            .setContentText("$session · ${if (muted) "Muted" else "Listening"}")
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(openApp())
            .addAction(action(if (muted) UNMUTE else MUTE, if (muted) "Unmute" else "Mute"))
            .addAction(Notification.Action.Builder(null as Icon?, "Open NetVoice", openApp()).build())
            .addAction(action(DISCONNECT, "Disconnect"))
            .build()

    private fun ListeningInvitation.notification(now: Long): Notification =
        Notification.Builder(this@NetVoiceService, INVITATION_CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("$caller invites you to a private call")
            .setCategory(Notification.CATEGORY_CALL)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setTimeoutAfter(deadlineMs - now)
            .setOnlyAlertOnce(true)
            .setContentIntent(openApp())
            .addAction(action(ACCEPT, "Accept", key))
            .addAction(action(DECLINE, "Decline", key))
            .build()

    private fun action(name: String, label: String, key: InvitationKey? = null): Notification.Action {
        val identity = Uri.Builder().scheme("netvoice").authority("listening").appendPath(checkNotNull(token))
        val intent = Intent(this, ListeningActionReceiver::class.java).setAction(name).putExtra(TOKEN, token)
        if (key != null) {
            intent.putExtra(GENERATION, key.generation).putExtra(INVITE_ID, key.id)
            identity.appendPath(key.generation.toString()).appendPath(key.id.toString())
        }
        intent.data = identity.build()
        val pending = PendingIntent.getBroadcast(this, 0, intent, PendingIntent.FLAG_IMMUTABLE)
        return Notification.Action.Builder(null as Icon?, label, pending).build()
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
    )

    private fun handleAction(intent: Intent) {
        if (intent.getStringExtra(TOKEN) != token) return
        when (intent.action) {
            MUTE -> client.setMuted(true)
            UNMUTE -> client.setMuted(false)
            DISCONNECT -> client.disconnect()
            ACCEPT, DECLINE -> {
                val generation = intent.getIntExtra(GENERATION, 0)
                val id = intent.getLongExtra(INVITE_ID, 0)
                val action = if (intent.action == ACCEPT) InvitationAction.ACCEPT else InvitationAction.DECLINE
                client.answerInvite(action, InvitationKey(generation, id))
            }
        }
    }

    companion object {
        // Internal so tests can check that application-update notifications never share these channels or ids.
        internal const val STATUS_CHANNEL = "netvoice_listening"
        internal const val INVITATION_CHANNEL = "netvoice_invitations"
        internal const val STATUS_ID = 1
        internal const val INVITATION_ID = 2
        private const val TOKEN = "service_token"
        private const val GENERATION = "connection_generation"
        private const val INVITE_ID = "invite_id"
        private const val MUTE = "com.netvoice.app.MUTE"
        private const val UNMUTE = "com.netvoice.app.UNMUTE"
        private const val DISCONNECT = "com.netvoice.app.DISCONNECT"
        private const val ACCEPT = "com.netvoice.app.ACCEPT"
        private const val DECLINE = "com.netvoice.app.DECLINE"

        @SuppressLint("StaticFieldLeak") // Only the running service instance, cleared in onDestroy.
        private var active: NetVoiceService? = null

        internal fun startIntent(context: Context, token: String): Intent =
            Intent(context, NetVoiceService::class.java).putExtra(TOKEN, token)

        internal fun stopActive(token: String) {
            active?.takeIf { it.token == token }?.apply {
                active = null
                cpu.drop()
                notifications.cancel(INVITATION_ID)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }

        internal fun deliver(intent: Intent) {
            active?.handleAction(intent)
        }

        internal fun refreshNotifications() {
            active?.apply {
                currentStatus = null
                currentInvitation = null
                onState(client.latest)
            }
        }
    }
}

/** An old notification action can never start a service or a new connection. */
class ListeningActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = NetVoiceService.deliver(intent)
}

package com.netvoice.app

/** Runs on the main thread. A stale start or stop cannot take ownership from a newer service. */
internal class ListeningLifecycle {
    var token: String? = null
        private set
    private var promoted = false

    fun request(token: String): Boolean {
        if (this.token != null) return false
        this.token = token
        return true
    }

    fun promote(token: String): Boolean {
        if (this.token != token || promoted) return false
        promoted = true
        return true
    }

    fun expireStart(token: String): Boolean = !promoted && release(token)

    fun release(token: String): Boolean {
        if (this.token != token) return false
        this.token = null
        promoted = false
        return true
    }
}

/**
 * Keeps the CPU running while Background Listening owns the connection. A foreground service alone does not
 * stop the CPU from suspending once the screen is off and playback is idle, and while it is suspended the
 * controller's uptime-based heartbeat stops, so the server drops the user after its heartbeat timeout. Held
 * only by the promoted listening service, it never starts audio capture. Main thread only.
 */
internal class ListeningCpuHold(private val acquire: () -> Unit, private val release: () -> Unit) {
    var held = false
        private set

    fun hold() {
        if (held) return
        acquire()
        held = true
    }

    fun drop() {
        if (!held) return
        held = false
        release()
    }
}

/** Only the visible app or a user-requested foreground service may keep the LAN client live. */
internal fun shouldKeepConnection(activityVisible: Boolean, serviceRequested: Boolean): Boolean =
    activityVisible || serviceRequested

/** A notification or a foreground service cannot grant microphone access to the controller. */
internal class PttForeground {
    @Volatile private var owner: Any? = null
    val visible: Boolean get() = owner != null

    @Synchronized fun resume(activity: Any) {
        owner = activity
    }

    @Synchronized fun pause(activity: Any): Boolean {
        if (owner !== activity) return false
        owner = null
        return true
    }

    @Synchronized fun startCapture(start: () -> Unit): Boolean {
        if (!visible) return false
        start()
        return true
    }
}

internal data class ListeningStatus(val connection: String, val session: String, val muted: Boolean) {
    companion object {
        fun from(state: UiState): ListeningStatus {
            val connection = when {
                state.link == Link.CONNECTED && state.secure == Secure.ESTABLISHED -> "Secure connection established"
                state.link != Link.CONNECTED && state.secure == Secure.ESTABLISHING -> "Establishing secure connection"
                state.link == Link.RECONNECTING -> "Reconnecting"
                else -> "Connecting"
            }
            val session = state.session?.let {
                if (it.isDirect) "Private · ${it.name}" else it.name
            } ?: if (state.link == Link.CONNECTED) "Lobby" else "Waiting for connection"
            return ListeningStatus(connection, session, state.muted)
        }
    }
}

internal data class ListeningInvitation(val key: InvitationKey, val caller: String, val deadlineMs: Long) {
    companion object {
        fun from(state: UiState, now: Long): ListeningInvitation? {
            val invite = state.invitation ?: return null
            val key = InvitationKey(state.connectionGeneration, invite.id)
            if (!InvitationAction.ACCEPT.matches(state, key, now)) return null
            return ListeningInvitation(key, invite.peerName, invite.deadlineMs)
        }
    }
}

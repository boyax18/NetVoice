package com.netvoice.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.net.Network
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import com.netvoice.app.audio.AudioCapture
import com.netvoice.app.audio.AudioPlayer
import com.netvoice.app.audio.JitterBuffer
import com.netvoice.app.audio.PlaybackSession
import com.netvoice.app.net.CommunicationTrust
import com.netvoice.app.net.ControlConnection
import com.netvoice.app.net.HandshakeInterruptedException
import com.netvoice.app.net.IdentityProblem
import com.netvoice.app.net.NetworkHelper
import com.netvoice.app.net.SecureChannel
import com.netvoice.app.net.SecureChannelException
import com.netvoice.app.net.SecureFailure
import com.netvoice.app.net.SecureSession
import com.netvoice.app.net.VoiceSocket
import com.netvoice.app.net.WifiAddress
import com.netvoice.app.net.WifiLink
import com.netvoice.app.net.WifiSelection
import com.netvoice.app.net.numericIpv4
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.Validation
import com.netvoice.app.protocol.VoiceKeys
import org.json.JSONArray
import org.json.JSONObject
import java.io.EOFException
import java.io.IOException
import java.net.Inet4Address
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.util.UUID

/**
 * NetVoice client controller. All state lives on one controller thread; network and audio threads post
 * events to it. Each TCP connection has a generation number so callbacks from old connections are ignored.
 * Immutable [UiState] snapshots are delivered to the UI on the main thread.
 */
class NetVoiceClient private constructor(private val context: Context) {
    fun interface Listener {
        fun onState(state: UiState)
    }

    private val handler = Handler(HandlerThread("nv-controller").apply { start() }.looper)
    private val main = Handler(Looper.getMainLooper())

    private val preferences = context.getSharedPreferences("netvoice", Context.MODE_PRIVATE)
    private val initial = UiState(backgroundListening = preferences.getBoolean(BACKGROUND_LISTENING, false))

    // Main thread only
    private var listener: Listener? = null
    private var serviceListener: Listener? = null
    private val listening = ListeningLifecycle()
    private var startedActivities = 0
    var latest = initial
        private set
    private val pttForeground = PttForeground()

    // Trusts only the NetVoice Communication CA compiled into this build (protocol/README.md §2.1).
    private val secureChannel by lazy { SecureChannel(CommunicationTrust.compiled, CommunicationTrust.withdrawn) }

    // Controller thread only
    private var state = initial
    private var connection: ControlConnection? = null
    @Volatile private var generation = 0
    private var activityVisible = false
    private var backgroundToken: String? = null
    private var releaseWifiObserver: (() -> Unit)? = null
    private var wifiObservation = 0
    private val wifi = WifiSelection<Network>()
    private var connectionWifi: WifiLink<Network>? = null
    private var target: Inet4Address? = null
    private var voice: VoiceSocket? = null
    private var sessionToken: String? = null
    private var wanted = false
    private var established = false
    private var resumeOnForeground = false
    private var reconnectAttempt = 0
    private var lastGroupId: Long? = null
    private var lastReceivedAt = 0L
    private var fatalError: String? = null
    private var byeReason: String? = null
    private var pttHeld = false
    private var grantedBurst = -1L
    private var talkSessionId = -1L
    private var capture: AudioCapture? = null
    private val jitter = JitterBuffer()
    private val player = AudioPlayer(jitter)
    private var lastDiag = ""
    private var busyNotice: String? = null

    // Serializes UDP admission with playback reset on mute, switch and reconnect.
    private val receiveLock = Any()
    private val playbackSession = PlaybackSession()
    private var selfId = -1L
    private var receiveMuted = false

    private val reconnectRunnable = Runnable { if (wanted && state.link == Link.RECONNECTING) openConnection() }
    private val requestTimeout = Runnable {
        if (state.ptt == Ptt.REQUESTING) update { copy(ptt = Ptt.IDLE, notice = "No response from the server") }
    }

    private val invitationTimeout = Runnable {
        val invite = state.invitation
        if (invite != null && SystemClock.elapsedRealtime() >= invite.deadlineMs) {
            update { copy(invitation = null, notice = Invitations.closedNotice(
                if (invite.waiting) "switch_timeout" else "expired", invite.incoming, invite.peerName,
            )) }
        }
    }

    // ---------------------------------------------------------------- activity lifecycle (main thread)
    /**
     * Called from Activity.onStart. Several activity instances can briefly overlap (for example when a
     * notification relaunches the task), so the newest started instance owns the listener and the client
     * is "in the foreground" while at least one instance is started.
     */
    fun activityStarted(l: Listener) {
        startedActivities++
        listener = l
        l.onState(latest)
        if (startedActivities == 1) onForeground()
    }

    fun activityResumed(l: Listener) {
        pttForeground.resume(l)
    }

    fun activityPaused(l: Listener) {
        if (pttForeground.pause(l)) pttUp()
    }

    /** Called from Activity.onStop. Only clears the listener if this instance still owns it. */
    fun activityStopped(l: Listener, changingConfigurations: Boolean) {
        if (listener === l) listener = null
        startedActivities = maxOf(0, startedActivities - 1)
        if (startedActivities == 0 && !changingConfigurations) {
            onBackground()
        }
    }

    // ---------------------------------------------------------------- UI and notification actions

    fun connect(host: String, username: String) {
        handler.post { doConnect(host, username, resume = false) }
        if (preferences.getBoolean(BACKGROUND_LISTENING, false)) requestListeningService()
    }
    fun disconnect() = handler.post { userDisconnect() }
    fun joinGroup(id: Long) = handler.post { send(JSONObject().put("type", "join").put("session_id", id)) }
    /** Requests a private call. The server decides whether the receiver needs to accept. */
    fun call(userId: Long) = handler.post { send(JSONObject().put("type", "call").put("user_id", userId)) }
    internal fun answerInvite(action: InvitationAction, key: InvitationKey) = handler.post {
        if (action.matches(state, key, SystemClock.elapsedRealtime())) {
            send(JSONObject().put("type", action.message).put("invite_id", key.id))
        }
    }
    fun leave() = handler.post { send(JSONObject().put("type", "leave")) }
    fun pttDown() = handler.post { onPttDown() }
    fun pttUp() = handler.post { onPttUp() }
    fun clearNotice() = handler.post { if (state.notice != null) update { copy(notice = null) } }
    fun notice(text: String) = handler.post { update { copy(notice = text) } }

    // Foreground service requests and callbacks run on the main thread.
    fun setBackgroundListening(enabled: Boolean) {
        preferences.edit().putBoolean(BACKGROUND_LISTENING, enabled).apply()
        handler.post { update { copy(backgroundListening = enabled) } }
        if (enabled) {
            if (latest.link != Link.DISCONNECTED) requestListeningService()
        } else {
            listening.token?.let(::stopListeningService)
            setMuted(false)
        }
    }

    private fun requestListeningService() {
        val token = UUID.randomUUID().toString()
        if (!listening.request(token)) return
        handler.post { backgroundToken = token }
        main.postDelayed({
            if (listening.expireStart(token)) finishListeningRequest(token, "Background Listening could not start.")
        }, SERVICE_START_TIMEOUT_MS)
        try {
            context.startForegroundService(NetVoiceService.startIntent(context, token))
        } catch (e: RuntimeException) {
            Log.w(TAG, "Could not start Background Listening", e)
            listeningServiceFailed(token)
        }
    }

    internal fun listeningServiceFailed(token: String) {
        if (listening.release(token)) finishListeningRequest(token, "Background Listening could not start.")
    }

    internal fun attachListeningService(token: String, l: Listener): Boolean {
        if (!listening.promote(token)) return false
        serviceListener = l
        l.onState(latest)
        handler.post {
            if (!wanted) main.post { stopListeningService(token) }
        }
        return true
    }

    internal fun listeningServiceEnded(token: String) {
        if (listening.release(token)) finishListeningRequest(token)
    }

    private fun stopListeningService(token: String) {
        if (!listening.release(token)) return
        finishListeningRequest(token)
        NetVoiceService.stopActive(token)
    }

    private fun finishListeningRequest(token: String, error: String? = null) {
        serviceListener = null
        handler.post {
            if (backgroundToken != token) return@post
            backgroundToken = null
            pauseIfNoOwner()
            if (error != null) update { copy(notice = error) }
        }
    }

    fun setMuted(muted: Boolean) = handler.post {
        if (state.muted == muted) return@post
        synchronized(receiveLock) {
            receiveMuted = muted
            if (muted) player.stop() else if (voice != null) player.start()
        }
        update { copy(muted = muted) }
    }

    private fun onBackground() = handler.post {
        activityVisible = false
        onPttUp()
        pauseIfNoOwner()
    }

    private fun pauseIfNoOwner() {
        if (shouldKeepConnection(activityVisible, backgroundToken != null)) return
        if (wanted) {
            resumeOnForeground = true
            closeConnection(sendBye = state.link == Link.CONNECTED)
            wanted = false
            update { copy(link = Link.DISCONNECTED, notice = "Paused while NetVoice is in the background") }
        }
        if (!wanted && releaseWifiObserver != null) {
            wifiObservation++
            releaseWifiObserver?.invoke()
            releaseWifiObserver = null
            wifi.clear()
        }
    }

    private fun onForeground() = handler.post {
        activityVisible = true
        if (releaseWifiObserver == null) {
            val observation = ++wifiObservation
            releaseWifiObserver = NetworkHelper.observe(context, handler) { network, addresses ->
                if (observation == wifiObservation) onWifiChanged(network, addresses)
            }
        }
        if (resumeOnForeground) {
            resumeOnForeground = false
            doConnect(state.host, state.username, resume = true)
        }
    }

    // ---------------------------------------------------------------- connection lifecycle
    private fun doConnect(host: String, username: String, resume: Boolean) {
        val literal = Validation.ipv4(host) ?: return
        if (!resume && wanted && literal == state.host && username.equals(state.username, ignoreCase = true)) {
            if (connection == null) openConnection()
            return
        }
        closeConnection(sendBye = state.link == Link.CONNECTED)
        target = numericIpv4(literal)
        wanted = true
        established = resume
        reconnectAttempt = 0
        if (!resume) {
            sessionToken = null
            lastGroupId = null
        }
        update { copy(host = literal, username = username, error = null, notice = null) }
        openConnection()
    }

    private fun onWifiChanged(network: Network, addresses: Set<WifiAddress>) {
        val hadWifi = wifi.select(target) != null
        wifi.update(network, addresses)
        val selected = connectionWifi
        if (selected != null && !wifi.isCurrent(selected)) {
            Log.i(TAG, "selected Wi-Fi lost or IPv4 changed")
            closeConnection(sendBye = false)
            openConnection()
        } else if (wanted && connection == null && !hadWifi && wifi.select(target) != null) {
            openConnection()
        } else {
            val address = wifiAddress()
            if (address != state.wifiAddress) update { copy(wifiAddress = address) }
        }
    }

    private fun wifiAddress(): String? =
        (connectionWifi ?: wifi.select(target))?.addresses?.firstOrNull()?.address?.hostAddress

    private fun openConnection() {
        handler.removeCallbacks(reconnectRunnable)
        val host = target ?: return
        val selected = wifi.select(host)
        if (selected == null) {
            update {
                copy(link = Link.RECONNECTING, wifiAddress = null,
                    error = "Waiting for Wi-Fi with an IPv4 address. Connect to the Wi-Fi that can reach the server.")
            }
            return
        }
        val gen = ++generation
        fatalError = null
        byeReason = null
        val conn = ControlConnection(host, Protocol.TCP_PORT, selected.network, secureChannel, object : ControlConnection.Listener {
            override fun onSecuring(connection: ControlConnection) {
                handler.post { if (gen == generation) update { copy(secure = Secure.ESTABLISHING) } }
            }

            override fun onConnected(connection: ControlConnection, session: SecureSession) {
                handler.post { if (gen == generation) onSecureConnected(session) }
            }

            override fun onMessage(connection: ControlConnection, message: JSONObject) {
                handler.post { if (gen == generation) onMessage(message) }
            }

            override fun onClosed(connection: ControlConnection, error: Throwable?) {
                handler.post { if (gen == generation) onConnectionLost(error) }
            }
        })
        connectionWifi = selected
        connection = conn
        val address = wifiAddress()
        update {
            copy(link = if (established) Link.RECONNECTING else Link.CONNECTING, secure = Secure.NONE,
                secureProtocol = null, wifiAddress = address)
        }
        Log.i(TAG, "connecting to ${state.host}:${Protocol.TCP_PORT} on Wi-Fi ${selected.network}")
        conn.start()
    }

    /** TLS is up and the server's identity verified: only now are the username and resume token sent. */
    private fun onSecureConnected(session: SecureSession) {
        lastReceivedAt = SystemClock.elapsedRealtime()
        Log.i(TAG, "secure channel ${session.protocol} ${session.cipherSuite}")
        update { copy(secureProtocol = session.protocol) }
        val hello = JSONObject()
            .put("type", "hello")
            .put("protocol", Protocol.VERSION)
            .put("username", state.username)
            .put("client", "android/${BuildConfig.VERSION_NAME}")
        sessionToken?.let { hello.put("resume_token", it) }
        send(hello)
        scheduleHeartbeat(generation)
    }

    private fun scheduleHeartbeat(gen: Int) {
        handler.postDelayed({
            if (gen != generation || connection == null) return@postDelayed
            val now = SystemClock.elapsedRealtime()
            if (now - lastReceivedAt > Protocol.HEARTBEAT_TIMEOUT_MS) {
                Log.w(TAG, "heartbeat timeout")
                onConnectionLost(SocketTimeoutException("heartbeat timeout"))
                return@postDelayed
            }
            send(JSONObject().put("type", "ping").put("t", now and 0xFFFFFFFFL))
            scheduleHeartbeat(gen)
        }, Protocol.HEARTBEAT_INTERVAL_MS)
    }

    private fun startVoiceMonitor(gen: Int, startedAt: Long) {
        handler.postDelayed({
            if (gen != generation) return@postDelayed
            val ready = voice?.isRegistered() == true
            if (!ready && state.voiceReady) stopTalking(sendRelease = true)
            val delayed = !ready && SystemClock.elapsedRealtime() - startedAt >= VOICE_CHECK_MS
            if (ready != state.voiceReady || delayed != state.voiceDelayed) {
                update { copy(voiceReady = ready, voiceDelayed = delayed) }
            }
            logDiagnostics()
            startVoiceMonitor(gen, startedAt)
        }, 1000)
    }

    private fun onConnectionLost(error: Throwable?, detail: String = describe(error)) {
        if (error != null) Log.d(TAG, "connection lost", error)
        // A failed server identity check or an unencrypted server stops the retries (spec §6). Other TLS failures
        // are retried like network errors, always with the same full TLS handshake and certificate check.
        if (error is SecureChannelException && error.failure != SecureFailure.ENCRYPTION && fatalError == null) {
            fatalError = detail
        }
        val wasEstablished = established
        closeConnection(sendBye = false)
        val fatal = fatalError
        when {
            fatal != null -> {
                wanted = false
                update { copy(link = Link.DISCONNECTED, error = fatal) }
            }
            byeReason == "replaced" -> {
                wanted = false
                update { copy(link = Link.DISCONNECTED, error = "This username was signed in again from another connection.") }
            }
            !wanted -> update { copy(link = Link.DISCONNECTED) }
            !wasEstablished -> {
                wanted = false
                update { copy(link = Link.DISCONNECTED, error = detail) }
            }
            else -> {
                val delay = minOf(MAX_BACKOFF_MS, 1000L shl minOf(reconnectAttempt, 3))
                // Local copy: inside update {} the UiState receiver's own reconnectAttempt would shadow the field.
                val attempt = ++reconnectAttempt
                val why = when (byeReason) {
                    "shutdown" -> "Server stopped."
                    "timeout" -> "Server timed out this connection."
                    else -> detail
                }
                Log.i(TAG, "connection lost ($why); reconnect attempt $attempt in $delay ms")
                update {
                    copy(link = Link.RECONNECTING, reconnectAttempt = attempt,
                        error = "Connection lost. $why Retrying (attempt $attempt)… You can enter the latest server IP below.")
                }
                handler.removeCallbacks(reconnectRunnable)
                handler.postDelayed(reconnectRunnable, delay)
            }
        }
        if (!wanted) backgroundToken?.let { token -> main.post { stopListeningService(token) } }
    }

    private fun userDisconnect() {
        wanted = false
        resumeOnForeground = false
        lastGroupId = null
        sessionToken = null
        closeConnection(sendBye = state.link == Link.CONNECTED)
        synchronized(receiveLock) { receiveMuted = false }
        update { copy(link = Link.DISCONNECTED, error = null, notice = null, muted = false) }
        backgroundToken?.let { token -> main.post { stopListeningService(token) } }
    }

    private fun closeConnection(sendBye: Boolean) {
        handler.removeCallbacks(reconnectRunnable)
        handler.removeCallbacks(requestTimeout)
        handler.removeCallbacks(invitationTimeout)
        val conn = connection
        connection = null
        connectionWifi = null
        generation++
        if (conn != null) {
            if (sendBye) conn.finish(JSONObject().put("type", "bye")) else conn.close()
        }
        voice?.close()
        voice = null
        stopTalking(sendRelease = false)
        synchronized(receiveLock) {
            playbackSession.clear()
            selfId = -1
            player.stop()
        }
        pttHeld = false
        state = state.copy(
            users = emptyList(), groups = emptyList(), session = null, ptt = Ptt.IDLE,
            voiceReady = false, voiceDelayed = false, selfId = null, invitation = null, notice = null,
            connectionGeneration = 0, secure = Secure.NONE, secureProtocol = null,
        )
    }

    private fun send(message: JSONObject) {
        val conn = connection
        if (conn == null || state.link != Link.CONNECTED && message.optString("type") != "hello") {
            if (message.optString("type") in USER_ACTIONS) update { copy(notice = "Not connected to the server") }
            return
        }
        conn.send(message)
    }

    // ---------------------------------------------------------------- server messages
    private fun onMessage(message: JSONObject) {
        lastReceivedAt = SystemClock.elapsedRealtime()
        when (message.optString("type")) {
            "welcome" -> onWelcome(message)
            "roster" -> onRoster(message)
            "session" -> onSession(message)
            "talk_granted" -> onGranted(message.getLong("session_id"), message.getLong("burst_id"))
            "talk_denied" -> onDenied(message)
            "talk_revoked" -> onRevoked(message.getLong("burst_id"))
            "invite", "invite_waiting" -> onInvite(message)
            "invite_closed" -> onInviteClosed(message)
            "voice_keys" -> onVoiceKeys(message)
            "error" -> onServerError(message)
            "bye" -> byeReason = message.optString("reason")
            "pong" -> Unit
        }
    }

    private fun onWelcome(m: JSONObject) {
        val conn = connection ?: return
        val selected = connectionWifi ?: return
        val gen = generation
        if (m.optInt("protocol", -1) != Protocol.VERSION) {
            fatalError = incompatibleText()
            onConnectionLost(null)
            return
        }
        val keys = try {
            VoiceKeys.parse(m.optJSONObject("voice"))
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "welcome without valid voice keys: ${e.message}")
            fatalError = "Encryption establishment failed: the server at ${state.host} sent no valid voice keys."
            onConnectionLost(null)
            return
        }
        val id = m.getLong("client_id")
        synchronized(receiveLock) { selfId = id }
        sessionToken = m.getString("session_token")
        established = true
        reconnectAttempt = 0
        val udpPort = m.getInt("udp_port")
        try {
            voice = VoiceSocket(conn.host, udpPort, id, keys, selected.network, onFailure = { error ->
                handler.post { if (gen == generation) onVoiceFailure(error, udpPort) }
            }) { packet ->
                synchronized(receiveLock) {
                    if (gen == generation && packet.clientId != selfId &&
                        playbackSession.admits(packet.sessionId, packet.burstId) && !receiveMuted
                    ) {
                        player.push(packet.burstId, packet.sequence, packet.payload, SystemClock.elapsedRealtime())
                    }
                }
            }.also { it.start() }
        } catch (e: Exception) {
            onVoiceFailure(e, udpPort)
            return
        }
        if (!state.muted) player.start()
        Log.i(TAG, "welcome: client_id=$id floor=${m.optString("floor_scope")} voice epoch ${keys.epoch}")
        update {
            copy(
                link = Link.CONNECTED, secure = Secure.ESTABLISHED, selfId = id, username = m.getString("username"), error = null,
                floorScope = m.optString("floor_scope", "session"), maxTalkMs = m.optLong("max_talk_ms", 60000),
                reconnectAttempt = 0,
                voicePort = udpPort, connectionGeneration = gen,
            )
        }
        startVoiceMonitor(gen, SystemClock.elapsedRealtime())
        lastGroupId?.let { send(JSONObject().put("type", "join").put("session_id", it)) }
    }

    private fun onVoiceFailure(error: Exception, port: Int) {
        Log.w(TAG, "UDP socket failed", error)
        onConnectionLost(error, "The Wi-Fi voice connection on UDP port $port failed.")
    }

    /** Key update (spec §4.4): install the next epoch's keys, then confirm with `voice_keys_ack`. */
    private fun onVoiceKeys(m: JSONObject) {
        val v = voice ?: return
        val keys = try {
            VoiceKeys.parse(m.optJSONObject("voice"))
        } catch (e: IllegalArgumentException) {
            null
        }
        if (keys == null || !v.installKeys(keys)) {
            // A fresh connection gets fresh keys; the current ones are never reused past their limit.
            Log.w(TAG, "invalid voice key update; reconnecting")
            onConnectionLost(IOException("invalid voice key update"), "The server sent an invalid voice key update.")
            return
        }
        Log.i(TAG, "voice keys updated to epoch ${keys.epoch}")
        send(JSONObject().put("type", "voice_keys_ack").put("epoch", keys.epoch))
    }

    private fun onRoster(m: JSONObject) {
        val users = m.getJSONArray("users").objects().map {
            User(it.getLong("id"), it.getString("name"), it.optLongOrNull("session_id"), it.optBoolean("speaking"))
        }
        val groups = m.getJSONArray("groups").objects().map {
            Group(it.getLong("id"), it.getString("name"), it.getInt("member_count"), it.optLongOrNull("speaker_id"))
        }
        val notice = clearBusyNoticeIfIdle(users, state.session)
        update { copy(users = users, groups = groups, notice = notice) }
    }

    /** A "someone is speaking" notice is dropped once nobody is speaking any more. Returns the notice to show. */
    private fun clearBusyNoticeIfIdle(users: List<User>, session: SessionInfo?): String? {
        val current = state.notice
        if (current == null || current != busyNotice) return current
        if (users.any { it.speaking } || session?.speakerId != null) return current
        busyNotice = null
        return null
    }

    private fun onSession(m: JSONObject) {
        val reason = m.optString("reason")
        val s = m.optJSONObject("session")
        val session = s?.let {
            SessionInfo(
                id = it.getLong("id"),
                kind = it.getString("kind"),
                name = it.getString("name"),
                members = it.getJSONArray("members").objects().map { mm -> Member(mm.getLong("id"), mm.getString("name")) },
                speakerId = it.optLongOrNull("speaker_id"),
                speakerName = if (it.isNull("speaker_name")) null else it.getString("speaker_name"),
                burstId = it.optLongOrNull("burst_id"),
            )
        }
        val old = state.session
        var notice = clearBusyNoticeIfIdle(state.users, session)
        if (session?.id != old?.id) {
            stopTalking(sendRelease = false) // leaving a session releases the floor on the server
            synchronized(receiveLock) {
                playbackSession.move(session?.id, session?.isDirect == false, old?.burstId)
                player.reset()
            }
            // Remember the actual group preceding this call, including a call received in the lobby
            // before an automatic group rejoin reaches the server.
            lastGroupId = when (session?.kind) {
                "group" -> session.id
                "direct" -> if (old?.isDirect == true) lastGroupId else old?.id
                else -> null
            }
            notice = when {
                session == null && reason == "call_ended" -> "Private call ended"
                session != null && reason == "call_ended" -> "Private call ended · back in ${session.name}"
                session != null && reason == "call" -> "Private call: ${session.name}"
                else -> null
            }
        } else if (state.ptt == Ptt.TALKING && session?.speakerId != selfId) {
            stopTalking(sendRelease = false) // defensive: server no longer lists us as speaker
        }
        update { copy(session = session, notice = notice) }
    }

    private fun onServerError(m: JSONObject) {
        val code = m.optString("code")
        val text = when (code) {
            "username_taken" -> "The username \"${state.username}\" is already in use."
            "invalid_username" -> "Usernames are 1–24 letters, digits, spaces, '.', '_' or '-'."
            "unsupported_protocol" -> incompatibleText()
            "server_full" -> "The server is full."
            "unknown_user" -> "That user is no longer connected."
            "peer_busy" -> sentence(m.optString("message", "That user is busy"))
            "already_in_call" -> "End your private call first."
            "invite_pending" -> "Answer or cancel the current private call invitation first."
            "unknown_invite" -> "That private call invitation is no longer available."
            "speaking" -> sentence(m.optString("message", "Someone is speaking"))
            else -> m.optString("message", code)
        }
        when {
            m.optBoolean("fatal") -> fatalError = text
            else -> update { copy(notice = text) }
        }
    }

    // ---------------------------------------------------------------- private-call invitations
    private fun onInvite(m: JSONObject) {
        val now = SystemClock.elapsedRealtime()
        val parsed = Invitations.parse(m) ?: return
        val previous = state.invitation?.takeIf { it.id == parsed.id && it.waiting == parsed.waiting }
        val deadline = minOf(now + parsed.timeoutMs, previous?.deadlineMs ?: Long.MAX_VALUE)
        if (deadline <= now) return
        val received = parsed.copy(deadlineMs = deadline)
        handler.removeCallbacks(invitationTimeout)
        handler.postDelayed(invitationTimeout, deadline - now)
        Log.i(TAG, "invitation ${received.id} ${if (received.incoming) "from" else "to"} ${received.peerName}")
        update { copy(invitation = received, notice = null) }
    }

    private fun onInviteClosed(m: JSONObject) {
        val current = state.invitation ?: return
        if (m.optLong("invite_id") != current.id) return
        handler.removeCallbacks(invitationTimeout)
        val reason = m.optString("reason")
        Log.i(TAG, "invitation ${current.id} $reason")
        val text = Invitations.closedNotice(reason, current.incoming, m.optString("peer_name", current.peerName))
        update { copy(invitation = null, notice = text ?: notice) }
    }

    // ---------------------------------------------------------------- push-to-talk
    private fun hasMicPermission() =
        context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    private fun onPttDown() {
        if (!pttForeground.visible) return
        pttHeld = true
        val session = state.session
        when {
            state.link != Link.CONNECTED -> update { copy(notice = "Not connected to the server") }
            session == null -> update { copy(notice = "Select a user or group first") }
            !hasMicPermission() -> update { copy(notice = "Microphone permission is required to talk") }
            voice?.isRegistered() != true -> update { copy(notice = "Wait for the voice link to be ready.") }
            state.ptt != Ptt.IDLE -> Unit
            else -> {
                talkSessionId = session.id
                send(JSONObject().put("type", "talk_request").put("session_id", session.id))
                handler.removeCallbacks(requestTimeout)
                handler.postDelayed(requestTimeout, REQUEST_TIMEOUT_MS)
                update { copy(ptt = Ptt.REQUESTING, notice = null) }
            }
        }
    }

    private fun onPttUp() {
        pttHeld = false
        when (state.ptt) {
            Ptt.TALKING -> {
                stopTalking(sendRelease = true)
                update { copy(ptt = Ptt.IDLE) }
            }
            Ptt.REQUESTING -> update { copy(ptt = Ptt.IDLE) } // a late grant is released in onGranted
            Ptt.IDLE -> Unit
        }
    }

    private fun onGranted(sessionId: Long, burst: Long) {
        handler.removeCallbacks(requestTimeout)
        if (state.ptt == Ptt.TALKING && burst == grantedBurst) return // duplicate grant
        val release = JSONObject().put("type", "talk_release").put("session_id", sessionId).put("burst_id", burst)
        if (sessionId != state.session?.id || !pttForeground.visible || !pttHeld || state.ptt != Ptt.REQUESTING) {
            send(release) // button already released or session changed
            return
        }
        val v = voice
        if (v == null) {
            send(release)
            update { copy(ptt = Ptt.IDLE, notice = "Voice channel unavailable") }
            return
        }
        grantedBurst = burst
        talkSessionId = sessionId
        val gen = generation
        val c = AudioCapture(
            startRecording = { record -> pttForeground.startCapture(record::startRecording) },
            onFrame = { frame, seq -> if (pttForeground.visible) v.sendAudio(sessionId, burst, seq, frame) },
            onError = { msg -> handler.post { if (gen == generation) onCaptureError(msg) } },
        )
        if (!c.start()) {
            grantedBurst = -1
            send(release)
            update { copy(ptt = Ptt.IDLE) }
            return
        }
        capture = c
        Log.i(TAG, "talking in session $sessionId burst $burst")
        update { copy(ptt = Ptt.TALKING, notice = null) }
    }

    private fun onDenied(m: JSONObject) {
        handler.removeCallbacks(requestTimeout)
        if (state.ptt == Ptt.TALKING) return
        val speaker = m.optLongOrNull("speaker_id")?.let { id -> state.users.firstOrNull { it.id == id }?.name }
        val text = when (m.optString("reason")) {
            "busy" -> "${speaker ?: "Someone"} is speaking. Wait until the channel is clear."
            "global_busy" -> "${speaker ?: "Someone"} is speaking on another channel (one speaker at a time)."
            "udp_not_registered" -> "Voice link is not ready yet. Try again in a moment."
            "switch_pending" -> "A private call is waiting for the channel to clear."
            else -> "You are not in this session."
        }
        busyNotice = if (m.optString("reason") in setOf("busy", "global_busy")) text else null
        update { copy(ptt = Ptt.IDLE, notice = text) }
    }

    private fun onRevoked(burst: Long) {
        if (burst != grantedBurst) return
        stopTalking(sendRelease = false)
        update { copy(ptt = Ptt.IDLE, notice = "Talk time limit reached (${state.maxTalkMs / 1000} s)") }
    }

    private fun onCaptureError(message: String) {
        if (state.ptt == Ptt.TALKING) {
            stopTalking(sendRelease = true)
            update { copy(ptt = Ptt.IDLE, notice = message) }
        }
    }

    /** Stops capture (after its last frame is sent) and optionally releases the floor. */
    private fun stopTalking(sendRelease: Boolean) {
        capture?.stop()
        capture = null
        if (sendRelease && grantedBurst > 0) {
            send(JSONObject().put("type", "talk_release").put("session_id", talkSessionId).put("burst_id", grantedBurst))
        }
        grantedBurst = -1
        if (state.ptt == Ptt.TALKING) state = state.copy(ptt = Ptt.IDLE)
    }

    // ---------------------------------------------------------------- helpers
    private fun logDiagnostics() {
        val v = voice ?: return
        val line = "udp sent=${v.sent.get()} recv=${v.received.get()} rejected=${v.rejected.get()} " +
            "auth_failed=${v.authFailed.get()} replay=${v.replayed.get()} epoch=${v.epoch} " +
            "registered=${v.isRegistered()} jitter[${jitter.stats}]"
        if (line != lastDiag) {
            lastDiag = line
            Log.i(TAG, "diag $line")
        }
    }

    private inline fun update(block: UiState.() -> UiState) {
        state = state.block()
        val snapshot = state
        main.post {
            latest = snapshot
            listener?.onState(snapshot)
            serviceListener?.onState(snapshot)
        }
    }

    private fun describe(error: Throwable?): String {
        val host = state.host
        val message = error?.message.orEmpty()
        val blocked = "EPERM" in message || "EACCES" in message || "Permission denied" in message
        return when {
            error == null || error is EOFException -> "The server closed the connection."
            error is SecureChannelException -> when (error.failure) {
                SecureFailure.IDENTITY -> identityText(error.identity, host)
                SecureFailure.INCOMPATIBLE -> incompatibleText()
                SecureFailure.ENCRYPTION -> "Encryption establishment failed with $host: no secure TLS connection " +
                    "could be agreed with this server. Your username was not sent."
            }
            error is HandshakeInterruptedException -> "The connection to $host was interrupted during the secure handshake."
            blocked -> "Local network access was denied. Check NetVoice's local network permission."
            message == "heartbeat timeout" -> "The NetVoice server stopped responding at $host."
            error is SocketTimeoutException -> "No response from $host on TCP port ${Protocol.TCP_PORT}. " +
                "Check the server's current IP and whether this Wi-Fi can reach it."
            error is ConnectException && "ECONNREFUSED" in message -> "Connection refused by $host. " +
                "Check that NetVoice is running at this IP on TCP port ${Protocol.TCP_PORT}."
            error is NoRouteToHostException || "ENETUNREACH" in message || "EHOSTUNREACH" in message ->
                "This Wi-Fi has no reachable path to $host. Check the Wi-Fi and the server's current IP."
            else -> "Could not reach $host over Wi-Fi. Check the server's current IP and Wi-Fi connection."
        }
    }

    private fun identityText(problem: IdentityProblem?, host: String): String {
        val why = when (problem) {
            IdentityProblem.NO_TRUST_ANCHOR -> "this NetVoice build has no trusted server certificate authority"
            IdentityProblem.WRONG_ADDRESS -> "its certificate is not issued for the address $host"
            IdentityProblem.EXPIRED -> "its certificate has expired, or this phone's date and time are wrong"
            IdentityProblem.NOT_YET_VALID -> "its certificate is not valid yet (check this phone's date and time)"
            IdentityProblem.NOT_A_SERVER_CERTIFICATE -> "its certificate is not a NetVoice server certificate"
            IdentityProblem.WITHDRAWN -> "its key has been withdrawn by the NetVoice administrator"
            IdentityProblem.UNTRUSTED, null -> "it is not a trusted NetVoice server"
        }
        return "Server identity verification failed: $why. Your username was not sent. " +
            "Check the server IP address or ask the NetVoice administrator."
    }

    private fun incompatibleText(): String =
        "Incompatible server version: the server at ${state.host} does not use the encrypted protocol of NetVoice " +
            "${BuildConfig.VERSION_NAME}. The server must be updated to NetVoice 1.5.0 or later."

    companion object {
        private const val TAG = "NetVoice"
        private const val MAX_BACKOFF_MS = 8000L
        private const val REQUEST_TIMEOUT_MS = 3000L
        private const val VOICE_CHECK_MS = 5000L
        private const val SERVICE_START_TIMEOUT_MS = 6000L
        private const val BACKGROUND_LISTENING = "background_listening"
        private val USER_ACTIONS = setOf("join", "call", "call_accept", "call_decline", "call_cancel", "leave", "talk_request")

        @SuppressLint("StaticFieldLeak") // holds the application context only
        @Volatile private var instance: NetVoiceClient? = null

        fun get(context: Context): NetVoiceClient =
            instance ?: synchronized(this) {
                instance ?: NetVoiceClient(context.applicationContext).also { instance = it }
            }
    }
}

/** Ends a server text ("Ana is speaking") with a period. Usernames are never re-cased. */
private fun sentence(text: String): String = if (text.endsWith(".")) text else "$text."

private fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

private fun JSONObject.optLongOrNull(name: String): Long? = if (!has(name) || isNull(name)) null else getLong(name)

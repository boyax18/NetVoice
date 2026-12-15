package com.netvoice.app

enum class Link { DISCONNECTED, CONNECTING, CONNECTED, RECONNECTING }

/**
 * Progress of the secure channel of the current connection attempt. [ESTABLISHED] is set only together with
 * [Link.CONNECTED], after the TLS handshake, the server identity check and valid voice keys in `welcome`.
 */
enum class Secure { NONE, ESTABLISHING, ESTABLISHED }

enum class Ptt { IDLE, REQUESTING, TALKING }

data class User(val id: Long, val name: String, val sessionId: Long?, val speaking: Boolean)

data class Group(val id: Long, val name: String, val memberCount: Int, val speakerId: Long?)

data class Member(val id: Long, val name: String)

data class SessionInfo(
    val id: Long,
    val kind: String,
    val name: String,
    val members: List<Member>,
    val speakerId: Long?,
    val speakerName: String?,
    val burstId: Long?,
) {
    val isDirect: Boolean get() = kind == "direct"
}

/** Immutable snapshot published to the UI on the main thread. */
data class UiState(
    val link: Link = Link.DISCONNECTED,
    val secure: Secure = Secure.NONE,
    /** Negotiated TLS version of the control channel, e.g. "TLSv1.3", once [secure] is [Secure.ESTABLISHED]. */
    val secureProtocol: String? = null,
    val host: String = "",
    val wifiAddress: String? = null,
    val username: String = "",
    val selfId: Long? = null,
    val error: String? = null,
    val notice: String? = null,
    val users: List<User> = emptyList(),
    val groups: List<Group> = emptyList(),
    val session: SessionInfo? = null,
    val ptt: Ptt = Ptt.IDLE,
    val voiceReady: Boolean = false,
    val voiceDelayed: Boolean = false,
    val voicePort: Int = 0,
    val floorScope: String = "session",
    val maxTalkMs: Long = 60000,
    val reconnectAttempt: Int = 0,
    val invitation: Invitation? = null,
    val backgroundListening: Boolean = false,
    val muted: Boolean = false,
    val connectionGeneration: Int = 0,
)

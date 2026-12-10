package com.netvoice.app

import org.json.JSONObject

/**
 * A pending private-call invitation (protocol/README.md §4.3). [incoming] = someone invites this user;
 * [timeoutMs] = time left when the server sent it.
 */
data class Invitation(
    val id: Long,
    val incoming: Boolean,
    val peerId: Long,
    val peerName: String,
    val timeoutMs: Long,
    val waiting: Boolean = false,
    val deadlineMs: Long = Long.MAX_VALUE,
)

internal data class InvitationKey(val generation: Int, val id: Long)

/** Pure invitation helpers, kept free of Android types so they run in JVM unit tests. */
object Invitations {
    const val DEFAULT_TIMEOUT_MS = 30_000L

    /** Parses a server `invite` message; returns null if it is malformed. */
    fun parse(m: JSONObject): Invitation? {
        val type = m.optString("type")
        if (type != "invite" && type != "invite_waiting") return null
        val direction = m.optString("direction")
        if (direction != "incoming" && direction != "outgoing") return null
        val id = m.optLong("invite_id", 0)
        val peerId = m.optLong("peer_id", 0)
        val peerName = m.opt("peer_name") as? String ?: return null
        if (id <= 0 || peerId <= 0 || peerName.isEmpty()) return null
        return Invitation(
            id, direction == "incoming", peerId, peerName,
            m.optLong("timeout_ms", DEFAULT_TIMEOUT_MS).coerceIn(0, 60_000),
            waiting = type == "invite_waiting",
        )
    }

    /** Text shown when an invitation closes, or null when the user caused it or the call opens. */
    fun closedNotice(reason: String, incoming: Boolean, peerName: String): String? = when (reason) {
        "declined" -> if (incoming) null else "$peerName declined the private call."
        "cancelled" -> if (incoming) "$peerName cancelled the private call invitation." else null
        "expired" -> if (incoming) "You missed a private call invitation from $peerName."
        else "$peerName did not answer the private call invitation."
        "disconnected" -> "$peerName disconnected. The private call invitation was closed."
        "session_changed" -> "The private call invitation closed after a session changed."
        "switch_timeout" -> "The channel stayed busy. The private call did not start."
        else -> null // "accepted": the session message announces the call
    }
}

internal enum class InvitationAction(val message: String, val incoming: Boolean) {
    ACCEPT("call_accept", true), DECLINE("call_decline", true), CANCEL("call_cancel", false);

    fun matches(state: UiState, key: InvitationKey, now: Long): Boolean {
        val invite = state.invitation ?: return false
        return state.link == Link.CONNECTED && state.connectionGeneration == key.generation &&
            invite.id == key.id && invite.incoming == incoming && (!invite.waiting || this == CANCEL) &&
            now < invite.deadlineMs
    }
}

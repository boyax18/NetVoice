package com.netvoice.app

import org.json.JSONObject

/**
 * A pending private-call invitation (protocol/README.md §4.3). [incoming] = someone invites this user;
 * [timeoutMs] = time left when the server sent it.
 */
data class Invitation(val id: Long, val incoming: Boolean, val peerId: Long, val peerName: String, val timeoutMs: Long)

/** Pure invitation helpers, kept free of Android types so they run in JVM unit tests. */
object Invitations {
    const val DEFAULT_TIMEOUT_MS = 30_000L

    /** Parses a server `invite` message; returns null if it is malformed. */
    fun parse(m: JSONObject): Invitation? {
        if (m.optString("type") != "invite") return null
        val direction = m.optString("direction")
        if (direction != "incoming" && direction != "outgoing") return null
        if (!m.has("invite_id") || !m.has("peer_id") || !m.has("peer_name")) return null
        return Invitation(
            m.getLong("invite_id"), direction == "incoming", m.getLong("peer_id"), m.getString("peer_name"),
            m.optLong("timeout_ms", DEFAULT_TIMEOUT_MS),
        )
    }

    /** Text shown when an invitation closes, or null when the user caused it or the call opens. */
    fun closedNotice(reason: String, incoming: Boolean, peerName: String): String? = when (reason) {
        "declined" -> if (incoming) null else "$peerName declined the private call."
        "cancelled" -> if (incoming) "$peerName cancelled the private call invitation." else null
        "expired" -> if (incoming) "You missed a private call invitation from $peerName."
        else "$peerName did not answer the private call invitation."
        "disconnected" -> "$peerName disconnected. The private call invitation was closed."
        else -> null // "accepted": the session message announces the call
    }
}

package com.netvoice.app.audio

/** Tracks UDP admission across membership changes on one TCP connection. */
internal class PlaybackSession {
    private var sessionId: Long? = null
    private var group = false
    private var latestBurst = 0L
    private val retiredGroupBursts = mutableMapOf<Long, Long>()

    fun move(id: Long?, isGroup: Boolean, previousBurst: Long?) {
        val oldId = sessionId
        if (oldId != null && group) {
            retiredGroupBursts[oldId] = maxOf(retiredGroupBursts[oldId] ?: 0L, latestBurst, previousBurst ?: 0L)
        }
        sessionId = id
        group = isGroup
        latestBurst = 0
    }

    fun admits(id: Long, burst: Long): Boolean {
        if (id != sessionId || burst <= (retiredGroupBursts[id] ?: 0L)) return false
        latestBurst = maxOf(latestBurst, burst)
        return true
    }

    fun clear() {
        sessionId = null
        group = false
        latestBurst = 0
        retiredGroupBursts.clear()
    }
}

package com.netvoice.app.audio

import java.util.TreeMap

/**
 * Bounded jitter buffer for one session's audio (spec §3.3).
 *
 * - Frames are ordered by sequence number within a talk burst.
 * - A newer burst id discards the previous burst; an older burst id is rejected as stale.
 * - Late (already played) and duplicate frames are dropped.
 * - A missing frame is concealed (attenuated repeat, then silence) once later frames prove it is lost,
 *   or skipped when the stream stalls.
 * - Capacity and a high-water mark bound memory and latency.
 *
 * Thread-safe: the UDP receive thread calls [push]; the playback thread calls [pop].
 */
class JitterBuffer(
    private val frameBytes: Int = 640,
    private val prebufferFrames: Int = 3,
    private val capacity: Int = 25,
    private val highWater: Int = 10,
    private val maxGapFrames: Int = 10,
    private val stallMs: Long = 60,
    private val idleMs: Long = 300,
) {
    enum class Kind { AUDIO, CONCEALED }

    class Frame(val data: ByteArray, val kind: Kind)

    class Stats {
        var received = 0L; var played = 0L; var concealed = 0L; var late = 0L; var duplicate = 0L
        var staleBurst = 0L; var overflow = 0L; var latencyTrim = 0L; var skipped = 0L
        override fun toString() =
            "received=$received played=$played concealed=$concealed late=$late duplicate=$duplicate " +
                "staleBurst=$staleBurst overflow=$overflow latencyTrim=$latencyTrim skipped=$skipped"
    }

    private val frames = TreeMap<Int, ByteArray>()
    private var burstId = -1L
    private var nextSeq = -1
    private var playing = false
    private var firstQueuedAt = 0L
    private var lastArrivalAt = 0L
    private var lastPlayed: ByteArray? = null
    private var lastWasReal = false
    val stats = Stats()

    @Synchronized
    fun reset() {
        frames.clear()
        burstId = -1L
        nextSeq = -1
        playing = false
        lastPlayed = null
        lastWasReal = false
    }

    @Synchronized
    fun currentBurst(): Long = burstId

    /** Returns true if the frame was queued. */
    @Synchronized
    fun push(burst: Long, seq: Int, payload: ByteArray, nowMs: Long): Boolean {
        if (payload.size != frameBytes) return false
        if (burst < burstId) {
            stats.staleBurst++
            return false
        }
        if (burst > burstId) {
            frames.clear()
            burstId = burst
            nextSeq = -1
            playing = false
            lastWasReal = false
        }
        if (nextSeq >= 0 && seq < nextSeq) {
            stats.late++
            return false
        }
        if (frames.containsKey(seq)) {
            stats.duplicate++
            return false
        }
        if (frames.size >= capacity) {
            frames.pollFirstEntry()
            stats.overflow++
        }
        if (frames.isEmpty()) firstQueuedAt = nowMs
        frames[seq] = payload
        lastArrivalAt = nowMs
        stats.received++
        return true
    }

    /** Milliseconds since the last accepted frame, or Long.MAX_VALUE if none. */
    @Synchronized
    fun idleFor(nowMs: Long): Long = if (lastArrivalAt == 0L) Long.MAX_VALUE else nowMs - lastArrivalAt

    /** Returns the next frame to play now, or null if nothing should be played yet. */
    @Synchronized
    fun pop(nowMs: Long): Frame? {
        if (frames.isEmpty()) {
            if (playing && nowMs - lastArrivalAt > idleMs) {
                playing = false // stream ended or stalled; re-prebuffer when audio resumes
                lastWasReal = false
            }
            return null
        }
        if (!playing) {
            val waited = nowMs - firstQueuedAt
            if (frames.size < prebufferFrames && waited < prebufferFrames * 20L + 20L) return null
            playing = true
            val first = frames.firstKey()
            if (nextSeq < 0 || first > nextSeq) nextSeq = first
        }
        if (frames.size > highWater) {
            while (frames.size > prebufferFrames) {
                frames.pollFirstEntry()
                stats.latencyTrim++
            }
            nextSeq = frames.firstKey()
        }
        frames.remove(nextSeq)?.let { return real(it) }
        val first = frames.firstKey()
        val gap = first - nextSeq
        return when {
            gap > maxGapFrames || nowMs - lastArrivalAt >= stallMs -> {
                stats.skipped += gap.toLong()
                nextSeq = first
                real(frames.remove(first)!!)
            }
            frames.size >= 2 -> conceal()
            else -> null // wait briefly for a reordered frame
        }
    }

    private fun real(data: ByteArray): Frame {
        nextSeq++
        stats.played++
        lastPlayed = data
        lastWasReal = true
        return Frame(data, Kind.AUDIO)
    }

    private fun conceal(): Frame {
        nextSeq++
        stats.concealed++
        val previous = lastPlayed
        val data = if (lastWasReal && previous != null) attenuate(previous) else ByteArray(frameBytes)
        lastWasReal = false
        return Frame(data, Kind.CONCEALED)
    }

    private fun attenuate(pcm: ByteArray): ByteArray {
        val out = ByteArray(pcm.size)
        var i = 0
        while (i + 1 < pcm.size) {
            val sample = ((pcm[i + 1].toInt() shl 8) or (pcm[i].toInt() and 0xFF)).toShort().toInt() / 2
            out[i] = sample.toByte()
            out[i + 1] = (sample shr 8).toByte()
            i += 2
        }
        return out
    }
}

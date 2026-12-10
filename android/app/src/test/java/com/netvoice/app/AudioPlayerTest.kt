package com.netvoice.app

import com.netvoice.app.audio.AudioPlayer
import com.netvoice.app.audio.JitterBuffer
import com.netvoice.app.audio.PlaybackTrack
import com.netvoice.app.audio.PlaybackSession
import com.netvoice.app.protocol.Protocol
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Test

class AudioPlayerTest {
    @Test
    fun oldPacketsCannotEnterANewSessionOrARejoinedGroup() {
        val session = PlaybackSession()
        session.move(1, isGroup = true, previousBurst = null)
        assertTrue(session.admits(1, 10))
        session.move(1000, isGroup = false, previousBurst = 11)
        assertFalse(session.admits(1, 11))
        assertTrue(session.admits(1000, 15))
        session.move(1, isGroup = true, previousBurst = 15)
        assertFalse(session.admits(1000, 15))
        assertFalse(session.admits(1, 11))
        assertTrue(session.admits(1, 12)) // a concurrent group's newer burst can be older than the call's burst
        session.clear()
        session.move(1, isGroup = true, previousBurst = null)
        assertTrue(session.admits(1, 1)) // a restarted server may reuse IDs
    }

    private class QueuedTrack : PlaybackTrack {
        val writes = LinkedBlockingQueue<Byte>()
        val queued = mutableListOf<Byte>()
        var flushes = 0
        var released = false

        override fun play() = Unit
        override fun pauseAndFlush() {
            queued.clear()
            flushes++
        }

        override fun write(frame: ByteArray): Int {
            queued.add(frame[0])
            writes.add(frame[0])
            return frame.size
        }

        override fun release() {
            released = true
        }
    }

    @Test
    fun switchFlushesHardwareQueueBeforePlayoutOfNewSession() {
        val track = QueuedTrack()
        val player = AudioPlayer(JitterBuffer(), clock = { 1000 }, open = { track })
        fun feed(burst: Long, value: Byte) {
            repeat(3) { sequence ->
                player.push(burst, sequence, ByteArray(Protocol.FRAME_BYTES) { value }, 1000)
            }
        }
        player.start()
        try {
            feed(1, 10)
            assertEquals(10.toByte(), track.writes.poll(2, TimeUnit.SECONDS))
            player.reset()
            assertTrue(track.queued.isEmpty())
            assertEquals(1, track.flushes)
            track.writes.clear()
            feed(2, 20)
            assertEquals(20.toByte(), track.writes.poll(2, TimeUnit.SECONDS))
        } finally {
            player.stop()
        }
        assertTrue(track.released)
        assertTrue(track.queued.isEmpty())
        assertEquals(2, track.flushes)
    }
}

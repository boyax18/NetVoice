package com.netvoice.app

import com.netvoice.app.audio.JitterBuffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class JitterBufferTest {
    private fun frame(tag: Int) = ByteArray(640) { if (it % 2 == 0) tag.toByte() else 0 }
    private fun tagOf(f: JitterBuffer.Frame?) = f!!.data[0].toInt()

    /** Pops everything currently playable, advancing the clock by one frame per pop. */
    private fun drain(jb: JitterBuffer, start: Long): List<JitterBuffer.Frame> {
        val out = mutableListOf<JitterBuffer.Frame>()
        var now = start
        while (true) {
            val f = jb.pop(now) ?: break
            out += f
            now += 20
        }
        return out
    }

    @Test
    fun prebuffersThenPlaysInOrder() {
        val jb = JitterBuffer()
        jb.push(1, 0, frame(10), 0)
        jb.push(1, 1, frame(11), 20)
        assertNull("waits for prebuffer", jb.pop(20))
        jb.push(1, 2, frame(12), 40)
        assertEquals(listOf(10, 11, 12), drain(jb, 40).map { tagOf(it) })
        assertEquals(3, jb.stats.played)
    }

    @Test
    fun shortBurstPlaysAfterPrebufferTimeout() {
        val jb = JitterBuffer()
        jb.push(1, 0, frame(1), 0)
        assertNull(jb.pop(50))
        assertEquals(1, tagOf(jb.pop(80)))
    }

    @Test
    fun reordersWithinWindow() {
        val jb = JitterBuffer()
        for ((seq, t) in listOf(0 to 0L, 2 to 20L, 1 to 25L, 3 to 40L)) jb.push(1, seq, frame(seq), t)
        assertEquals(listOf(0, 1, 2, 3), drain(jb, 40).map { tagOf(it) })
        assertEquals(0, jb.stats.concealed)
    }

    @Test
    fun waitsBrieflyThenConcealsLoss() {
        val jb = JitterBuffer()
        for (seq in 0..2) jb.push(1, seq, frame(seq), seq * 20L)
        assertEquals(3, drain(jb, 40).size)
        jb.push(1, 4, frame(4), 80) // seq 3 missing
        assertNull("one frame after the gap: wait for reordering", jb.pop(85))
        jb.push(1, 5, frame(5), 100)
        val concealed = jb.pop(100)!!
        assertEquals(JitterBuffer.Kind.CONCEALED, concealed.kind)
        assertEquals("attenuated copy of the previous frame", 1, concealed.data[0].toInt())
        assertEquals(listOf(4, 5), drain(jb, 120).map { tagOf(it) })
        assertEquals(1, jb.stats.concealed)
    }

    @Test
    fun skipsGapWhenStreamStalls() {
        val jb = JitterBuffer()
        for (seq in 0..2) jb.push(1, seq, frame(seq), seq * 20L)
        drain(jb, 40)
        jb.push(1, 5, frame(5), 100)
        assertNull(jb.pop(110))
        assertEquals(5, tagOf(jb.pop(160))) // 60 ms without arrivals: skip 3 and 4
        assertEquals(2, jb.stats.skipped)
    }

    @Test
    fun dropsDuplicatesAndLateFrames() {
        val jb = JitterBuffer()
        for (seq in 0..2) jb.push(1, seq, frame(seq), 0)
        assertFalse(jb.push(1, 1, frame(1), 0))
        drain(jb, 100)
        assertFalse(jb.push(1, 0, frame(0), 120))
        assertEquals(1, jb.stats.duplicate)
        assertEquals(1, jb.stats.late)
    }

    @Test
    fun newBurstReplacesOldAndStaleBurstRejected() {
        val jb = JitterBuffer()
        jb.push(5, 0, frame(50), 0)
        jb.push(5, 1, frame(51), 0)
        assertTrue(jb.push(6, 0, frame(60), 10))
        assertFalse("older burst is stale", jb.push(5, 2, frame(52), 15))
        jb.push(6, 1, frame(61), 20)
        jb.push(6, 2, frame(62), 40)
        assertEquals(listOf(60, 61, 62), drain(jb, 40).map { tagOf(it) })
        assertEquals(1, jb.stats.staleBurst)
    }

    @Test
    fun resetForgetsBurstHistory() {
        val jb = JitterBuffer()
        jb.push(9, 0, frame(1), 0)
        jb.reset()
        assertTrue("after a session change or reconnect, lower burst ids are valid again", jb.push(1, 0, frame(2), 0))
    }

    @Test
    fun boundsCapacityAndLatency() {
        val jb = JitterBuffer(capacity = 25, highWater = 10)
        for (seq in 0 until 40) jb.push(1, seq, frame(seq), 0)
        assertEquals(15, jb.stats.overflow)
        val first = jb.pop(0)!!
        assertEquals("trimmed to the newest frames to cap latency", 37, tagOf(first))
        assertEquals(22, jb.stats.latencyTrim)
    }

    @Test
    fun rejectsWrongFrameSize() {
        assertFalse(JitterBuffer().push(1, 0, ByteArray(100), 0))
    }
}

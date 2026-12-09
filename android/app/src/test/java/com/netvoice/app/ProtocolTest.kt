package com.netvoice.app

import com.netvoice.app.protocol.Framing
import com.netvoice.app.protocol.PacketCodec
import com.netvoice.app.protocol.PacketException
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.Validation
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.io.File
import java.io.IOException
import java.io.InputStream

/** Checks the Kotlin codec against the shared vectors in protocol/test_vectors.json. */
class ProtocolTest {
    private val vectors: JSONObject by lazy {
        var dir: File? = File("").absoluteFile
        while (dir != null && !File(dir, "protocol/test_vectors.json").exists()) dir = dir.parentFile
        requireNotNull(dir) { "protocol/test_vectors.json not found above ${File("").absolutePath}" }
        JSONObject(File(dir, "protocol/test_vectors.json").readText())
    }

    private fun hex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    private fun ByteArray.hex() = joinToString("") { "%02x".format(it) }

    @Test
    fun validUdpVectorsDecodeAndReencodeExactly() {
        val valid = vectors.getJSONArray("udp_valid")
        assertEquals(4, valid.length())
        for (i in 0 until valid.length()) {
            val v = valid.getJSONObject(i)
            val data = hex(v.getString("hex"))
            val p = PacketCodec.decode(data)
            assertEquals(v.getString("name"), v.getInt("type"), p.type)
            assertEquals(v.getLong("client_id"), p.clientId)
            assertEquals(v.getLong("session_id"), p.sessionId)
            assertEquals(v.getLong("burst_id"), p.burstId)
            assertEquals(v.getInt("sequence"), p.sequence)
            assertEquals(v.getString("payload_hex"), p.payload.hex())
            assertArrayEquals(data, PacketCodec.encode(p.type, p.clientId, p.sessionId, p.burstId, p.sequence, p.payload))
        }
    }

    @Test
    fun invalidUdpVectorsAreRejectedWithReason() {
        val invalid = vectors.getJSONArray("udp_invalid")
        assertEquals(8, invalid.length())
        for (i in 0 until invalid.length()) {
            val v = invalid.getJSONObject(i)
            try {
                PacketCodec.decode(hex(v.getString("hex")))
                fail("${v.getString("name")} accepted")
            } catch (e: PacketException) {
                assertEquals(v.getString("name"), v.getString("reason"), e.reason)
            }
        }
    }

    @Test
    fun decodeHonoursDatagramLength() {
        val packet = PacketCodec.encode(3, 1, 2, 3, 4, ByteArray(640) { it.toByte() })
        val buffer = packet + ByteArray(100) // receive buffer larger than datagram
        assertEquals(4, PacketCodec.decode(buffer, packet.size).sequence)
    }

    @Test
    fun tcpVectorsDecode() {
        val frames = vectors.getJSONArray("tcp_frames")
        for (i in 0 until frames.length()) {
            val v = frames.getJSONObject(i)
            val body = Framing.read(DataInputStream(ByteArrayInputStream(hex(v.getString("hex")))))
            val expected = v.getJSONObject("object")
            val actual = JSONObject(body)
            assertEquals(expected.keys().asSequence().toSet(), actual.keys().asSequence().toSet())
            for (key in expected.keys()) assertEquals(key, expected.get(key).toString(), actual.get(key).toString())
        }
    }

    @Test
    fun framingRoundTripWithPartialReads() {
        val stream = Framing.encode("""{"type":"ping","t":1}""") + Framing.encode("""{"type":"hello","username":"Ana María"}""")
        // An input stream that returns one byte per read() call, like a slow TCP connection.
        val trickle = object : InputStream() {
            var i = 0
            override fun read(): Int = if (i < stream.size) stream[i++].toInt() and 0xFF else -1
            override fun read(b: ByteArray, off: Int, len: Int): Int {
                if (len == 0) return 0
                val c = read()
                if (c < 0) return -1
                b[off] = c.toByte()
                return 1
            }
        }
        val input = DataInputStream(trickle)
        assertEquals("ping", JSONObject(Framing.read(input)).getString("type"))
        assertEquals("Ana María", JSONObject(Framing.read(input)).getString("username"))
    }

    @Test(expected = IOException::class)
    fun oversizedFrameRejected() {
        Framing.read(DataInputStream(ByteArrayInputStream(byteArrayOf(0, 1, 0, 1))))
    }

    @Test
    fun defaultControlPortMatchesServer() {
        // server/netvoice/protocol.py TCP_PORT; the UDP port is learned from welcome.udp_port.
        assertEquals(6000, Protocol.TCP_PORT)
    }

    @Test
    fun usernameAndIpv4Validation() {
        assertEquals("Ana María", Validation.username("  Ana María "))
        for (bad in listOf("", "   ", "a".repeat(25), "bad/name", "tab\tname")) assertNull(bad, Validation.username(bad))
        assertEquals("192.168.1.10", Validation.ipv4(" 192.168.1.10 "))
        for (bad in listOf("", "192.168.1", "192.168.1.256", "1.2.3.4.5", "01.2.3.4", "a.b.c.d", "host.local")) {
            assertNull(bad, Validation.ipv4(bad))
        }
    }
}

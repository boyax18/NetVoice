package com.netvoice.app

import com.netvoice.app.net.CommunicationTrust
import com.netvoice.app.protocol.Framing
import com.netvoice.app.protocol.KeyMaterial
import com.netvoice.app.protocol.PacketCodec
import com.netvoice.app.protocol.PacketException
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.ReceiveKey
import com.netvoice.app.protocol.SendKey
import com.netvoice.app.protocol.Validation
import com.netvoice.app.protocol.VoiceCrypto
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
import java.math.BigInteger
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate

/** Checks the Kotlin codec and voice crypto against the shared protocol-2 vectors in protocol/test_vectors.json. */
class ProtocolTest {
    private val vectors: JSONObject by lazy {
        var dir: File? = File("").absoluteFile
        while (dir != null && !File(dir, "protocol/test_vectors.json").exists()) dir = dir.parentFile
        requireNotNull(dir) { "protocol/test_vectors.json not found above ${File("").absolutePath}" }
        JSONObject(File(dir, "protocol/test_vectors.json").readText())
    }
    private val aead: JSONObject get() = vectors.getJSONObject("aead")

    private fun hex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
    private fun ByteArray.hex() = joinToString("") { "%02x".format(it) }
    private fun material() = KeyMaterial(aead.getLong("key_id"), hex(aead.getString("key_hex")), hex(aead.getString("iv_hex")))
    private fun JSONObject.packetNumber(): Long = BigInteger(get("packet_number").toString()).toLong()

    @Test
    fun noncesMatchVectors() {
        val iv = hex(aead.getString("iv_hex"))
        val nonces = aead.getJSONArray("nonces")
        assertEquals(6, nonces.length())
        for (i in 0 until nonces.length()) {
            val v = nonces.getJSONObject(i)
            assertEquals(v.toString(), v.getString("nonce_hex"), VoiceCrypto.nonce(iv, v.packetNumber()).hex())
        }
    }

    @Test
    fun validVectorsOpenAndSealExactly() {
        val valid = aead.getJSONArray("valid")
        assertEquals(6, valid.length())
        for (i in 0 until valid.length()) {
            val v = valid.getJSONObject(i)
            val name = v.getString("name")
            val data = hex(v.getString("hex"))
            val header = PacketCodec.decodeHeader(data)
            assertEquals(name, v.getInt("type"), header.type)
            assertEquals(name, 0x01020304L, header.keyId)
            assertEquals(name, v.packetNumber(), header.packetNumber)

            val inner = ByteArray(Protocol.UDP_RECV_BUFFER)
            val length = ReceiveKey(material()).open(data, data.size, header.packetNumber, inner)
            assertEquals(name, v.getString("inner_hex"), inner.copyOf(length).hex())
            if (header.type == Protocol.TYPE_AUDIO) {
                val packet = PacketCodec.decodeAudioInner(inner, length)
                assertEquals(name, v.getLong("client_id"), packet.clientId)
                assertEquals(name, v.getLong("session_id"), packet.sessionId)
                assertEquals(name, v.getLong("burst_id"), packet.burstId)
                assertEquals(name, v.getInt("sequence"), packet.sequence)
                for (s in 0 until Protocol.FRAME_SAMPLES) { // payload rule: sample[i] = i*100 - 16000, little-endian
                    val sample = (packet.payload[2 * s].toInt() and 0xFF) or (packet.payload[2 * s + 1].toInt() shl 8)
                    assertEquals(name, s * 100 - 16000, sample.toShort().toInt())
                }
            }
            if (header.type == Protocol.TYPE_CHALLENGE) {
                val challenge = ByteArray(Protocol.CHALLENGE_BYTES)
                assertEquals(name, v.getLong("echoed_register"), PacketCodec.decodeChallengeInner(inner, length, challenge))
                assertEquals(name, v.getString("challenge_hex"), challenge.hex())
            }
            if (header.type == Protocol.TYPE_RESPONSE) {
                assertEquals(name, v.getString("challenge_hex"), inner.copyOf(length).hex()) // the challenge, returned
            }

            // Sealing the same inner plaintext at the same packet number reproduces the datagram byte for byte.
            val key = SendKey(material()).apply { nextPacketNumber = header.packetNumber }
            val out = ByteArray(Protocol.datagramSize(header.type))
            val sealed = key.seal(header.type, inner, length, out)
            assertEquals(name, data.size, sealed)
            assertArrayEquals(name, data, out)
        }
    }

    @Test
    fun unauthenticVectorsFailAuthentication() {
        val unauthentic = aead.getJSONArray("unauthentic")
        assertEquals(6, unauthentic.length())
        for (i in 0 until unauthentic.length()) {
            val v = unauthentic.getJSONObject(i)
            val data = hex(v.getString("hex"))
            val header = PacketCodec.decodeHeader(data) // the layout is valid; only the AEAD check fails
            try {
                ReceiveKey(material()).open(data, data.size, header.packetNumber, ByteArray(Protocol.UDP_RECV_BUFFER))
                fail("${v.getString("name")} accepted")
            } catch (e: PacketException) {
                assertEquals(v.getString("name"), "auth_failed", e.reason)
            }
        }
    }

    @Test
    fun invalidLayoutVectorsAreRejectedWithReason() {
        val invalid = vectors.getJSONArray("udp_invalid")
        assertEquals(9, invalid.length())
        for (i in 0 until invalid.length()) {
            val v = invalid.getJSONObject(i)
            try {
                PacketCodec.decodeHeader(hex(v.getString("hex")))
                fail("${v.getString("name")} accepted")
            } catch (e: PacketException) {
                assertEquals(v.getString("name"), v.getString("reason"), e.reason)
            }
        }
    }

    @Test
    fun challengeInnerRejectsWrongSizes() {
        val challenge = ByteArray(Protocol.CHALLENGE_BYTES)
        for (length in listOf(0, Protocol.CHALLENGE_INNER_SIZE - 1, Protocol.CHALLENGE_INNER_SIZE + 1)) {
            try {
                PacketCodec.decodeChallengeInner(ByteArray(64), length, challenge)
                fail("length $length accepted")
            } catch (e: PacketException) {
                assertEquals("bad_length", e.reason)
            }
        }
    }

    @Test
    fun datagramSizesMatchVectors() {
        val sizes = vectors.getJSONObject("sizes")
        assertEquals(sizes.getInt("register"), Protocol.datagramSize(Protocol.TYPE_REGISTER))
        assertEquals(sizes.getInt("register_ack"), Protocol.datagramSize(Protocol.TYPE_REGISTER_ACK))
        assertEquals(sizes.getInt("audio"), Protocol.datagramSize(Protocol.TYPE_AUDIO))
        assertEquals(sizes.getInt("challenge"), Protocol.datagramSize(Protocol.TYPE_CHALLENGE))
        assertEquals(sizes.getInt("response"), Protocol.datagramSize(Protocol.TYPE_RESPONSE))
        assertEquals(sizes.getInt("header"), Protocol.HEADER_SIZE)
        assertEquals(sizes.getInt("tag"), Protocol.TAG_SIZE)
        assertEquals(-1, Protocol.datagramSize(9))
    }

    @Test
    fun decodeHonoursDatagramLength() {
        val data = hex(aead.getJSONArray("valid").getJSONObject(2).getString("hex"))
        val buffer = data + ByteArray(100) // receive buffer larger than the datagram
        assertEquals(7L, PacketCodec.decodeHeader(buffer, data.size).packetNumber)
        try {
            PacketCodec.decodeHeader(buffer, data.size + 1)
            fail("trailing byte accepted")
        } catch (e: PacketException) {
            assertEquals("bad_length", e.reason)
        }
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
    fun protocolVersionAndControlPortMatchServer() {
        // server/netvoice/protocol.py PROTOCOL_VERSION, UDP_VERSION and TCP_PORT; the UDP port comes from welcome.udp_port.
        assertEquals(2, Protocol.VERSION)
        assertEquals(2, Protocol.UDP_VERSION)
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

    @Test
    fun withdrawnKeyValueMatchesTheServerTool() {
        // server/certificates.py inspect prints this value for the owner's denylist (test_certificates.py checks the
        // same vector); a mismatch would leave a withdrawn key trusted.
        val vector = vectors.getJSONObject("withdrawn_key")
        val certificate = CertificateFactory.getInstance("X.509")
            .generateCertificate(vector.getString("certificate_pem").byteInputStream()) as X509Certificate
        assertEquals(vector.getString("public_key_sha256"), CommunicationTrust.publicKeySha256(certificate))
        assertEquals(vector.getString("certificate_sha256"),
            MessageDigest.getInstance("SHA-256").digest(certificate.encoded).hex())
    }
}

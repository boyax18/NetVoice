package com.netvoice.app

import com.netvoice.app.protocol.KeyMaterial
import com.netvoice.app.protocol.PacketCodec
import com.netvoice.app.protocol.PacketException
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.ReceiveKey
import com.netvoice.app.protocol.ReplayWindow
import com.netvoice.app.protocol.SendKey
import com.netvoice.app.protocol.VoiceKeyRing
import com.netvoice.app.protocol.VoiceKeys
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.security.SecureRandom
import java.util.Base64

/** Protocol-2 voice protection on the client (protocol/README.md §4.1, §4.4). Keys here are random test values. */
class VoiceCryptoTest {
    private val random = SecureRandom()
    private fun bytes(n: Int) = ByteArray(n).also(random::nextBytes)
    private fun material(keyId: Long) = KeyMaterial(keyId, bytes(32), bytes(12))

    private fun audioInner(sequence: Int, sessionId: Long = 1, burstId: Long = 7, clientId: Long = 3): ByteArray =
        ByteArray(Protocol.AUDIO_INNER_SIZE).also {
            PacketCodec.encodeAudioInner(it, clientId, sessionId, burstId, sequence, ByteArray(Protocol.FRAME_BYTES) { s -> s.toByte() })
        }

    private fun seal(key: SendKey, inner: ByteArray = audioInner(0), type: Int = Protocol.TYPE_AUDIO): ByteArray {
        val out = ByteArray(Protocol.datagramSize(type))
        assertEquals(out.size, key.seal(type, inner, inner.size, out))
        return out
    }

    private fun open(key: ReceiveKey, data: ByteArray): ByteArray {
        val header = PacketCodec.decodeHeader(data)
        val out = ByteArray(Protocol.UDP_RECV_BUFFER)
        return out.copyOf(key.open(data, data.size, header.packetNumber, out))
    }

    private fun rejection(key: ReceiveKey, data: ByteArray): String = try {
        open(key, data)
        "accepted"
    } catch (e: PacketException) {
        e.reason
    }

    @Test
    fun sealedAudioRoundTripsAndPacketNumbersIncrease() {
        val m = material(11)
        val sender = SendKey(m)
        val receiver = ReceiveKey(m)
        val first = seal(sender, audioInner(0))
        val second = seal(sender, audioInner(1))
        assertEquals(0L, PacketCodec.decodeHeader(first).packetNumber)
        assertEquals(1L, PacketCodec.decodeHeader(second).packetNumber)
        assertNotEquals(first.copyOfRange(16, 32).toList(), second.copyOfRange(16, 32).toList())
        val packet = PacketCodec.decodeAudioInner(open(receiver, second))
        assertEquals(3L, packet.clientId)
        assertEquals(1L, packet.sessionId)
        assertEquals(7L, packet.burstId)
        assertEquals(1, packet.sequence)
        assertArrayEquals(ByteArray(Protocol.FRAME_BYTES) { it.toByte() }, packet.payload)
    }

    @Test
    fun duplicateAndReplayedDatagramsAreRejected() {
        val m = material(12)
        val sender = SendKey(m)
        val receiver = ReceiveKey(m)
        val datagram = seal(sender)
        open(receiver, datagram)
        assertEquals("replay", rejection(receiver, datagram))
        assertEquals("replay", rejection(receiver, datagram.copyOf()))
    }

    @Test
    fun reorderingWithinTheWindowIsAcceptedButTooOldIsNot() {
        val m = material(13)
        val sender = SendKey(m)
        val receiver = ReceiveKey(m)
        val datagrams = (0 until 200).map { seal(sender, audioInner(it)) }
        for (i in listOf(5, 3, 4, 0, 2, 1)) open(receiver, datagrams[i])
        open(receiver, datagrams[199])
        assertEquals("replay", rejection(receiver, datagrams[71])) // 199 - 71 = 128: outside the window
        open(receiver, datagrams[72]) // 199 - 72 = 127: late but inside the window
        assertEquals("replay", rejection(receiver, datagrams[72]))
        assertEquals("replay", rejection(receiver, datagrams[5]))
    }

    @Test
    fun replayWindowMatchesTheServerSemantics() {
        val window = ReplayWindow(128)
        assertTrue(window.fresh(0))
        window.mark(0)
        assertFalse(window.fresh(0))
        window.mark(45)
        window.mark(300)
        assertFalse(window.fresh(172)) // 300 - 172 = 128: outside the window
        assertFalse(window.fresh(45)) // too old
        assertTrue(window.fresh(173)) // shares a slot with the stale 45, which must not count as 173
        window.mark(173)
        assertFalse(window.fresh(173))
        assertTrue(window.fresh(174))
        assertTrue(window.fresh(301))
    }

    @Test
    fun failedAuthenticationDoesNotConsumeThePacketNumber() {
        val m = material(14)
        val sender = SendKey(m)
        val receiver = ReceiveKey(m)
        val genuine = seal(sender)
        val tampered = genuine.copyOf().also { it[40] = (it[40].toInt() xor 1).toByte() }
        assertEquals("auth_failed", rejection(receiver, tampered))
        open(receiver, genuine) // still fresh after the forgery
    }

    @Test
    fun modifiedHeaderCiphertextOrTagIsRejected() {
        val m = material(15)
        val sender = SendKey(m)
        val genuine = seal(sender)
        // Packet number (authenticated header field), ciphertext and tag each fail authentication.
        val positions = listOf(15, Protocol.HEADER_SIZE, 300, genuine.size - 1)
        for (at in positions) {
            val tampered = genuine.copyOf().also { it[at] = (it[at].toInt() xor 0x40).toByte() }
            assertEquals("byte $at", "auth_failed", rejection(ReceiveKey(m), tampered))
        }
        // Changing the type or the version is a layout error before any decryption.
        val retyped = genuine.copyOf().also { it[3] = Protocol.TYPE_REGISTER.toByte() }
        try {
            PacketCodec.decodeHeader(retyped)
            fail("retyped datagram accepted")
        } catch (e: PacketException) {
            assertEquals("bad_length", e.reason)
        }
    }

    @Test
    fun anotherConnectionsKeyCannotInjectAudio() {
        val mine = material(21)
        val other = material(21) // same key id, different key: cross-session injection
        val forged = seal(SendKey(other))
        assertEquals("auth_failed", rejection(ReceiveKey(mine), forged))
        val ring = VoiceKeyRing(VoiceKeys(0, material(30), mine))
        assertNull(ring.receiveKey(99)) // a datagram naming a key this client does not hold
        assertSame(ring.receiveKey(21), ring.receiveKey(21))
    }

    @Test
    fun packetNumberLimitIsEnforcedBothWays() {
        val m = material(16)
        val limited = SendKey(m, limit = 3)
        repeat(3) { seal(limited) }
        assertTrue(limited.exhausted)
        try {
            seal(limited)
            fail("sealed past the limit")
        } catch (e: PacketException) {
            assertEquals("key_exhausted", e.reason)
        }
        val sender = SendKey(m).apply { nextPacketNumber = 5 }
        val atLimit = seal(sender)
        assertEquals("key_exhausted", rejection(ReceiveKey(m, limit = 5), atLimit))
        // A packet number of 2^63 or more is negative as a Long and is never accepted.
        val huge = atLimit.copyOf().also { it[8] = 0x80.toByte() }
        assertEquals("key_exhausted", rejection(ReceiveKey(m), huge))
    }

    @Test
    fun keyUpdateKeepsThePreviousDownlinkKeyForInFlightDatagrams() {
        val up0 = material(101)
        val down0 = material(102)
        val ring = VoiceKeyRing(VoiceKeys(0, up0, down0))
        val server0 = SendKey(down0)
        val inFlight = seal(server0)

        val up1 = material(201)
        val down1 = material(202)
        assertFalse(ring.update(VoiceKeys(2, up1, down1))) // must be the next epoch
        assertFalse(ring.update(VoiceKeys(0, up1, down1)))
        assertEquals(0L, ring.epoch)
        assertTrue(ring.update(VoiceKeys(1, up1, down1)))
        assertEquals(1L, ring.epoch)

        // Uplink: sealed with the new key at once.
        val out = ByteArray(Protocol.datagramSize(Protocol.TYPE_REGISTER))
        ring.seal(Protocol.TYPE_REGISTER, ByteArray(0), 0, out)
        assertEquals(201L, PacketCodec.decodeHeader(out).keyId)
        open(ReceiveKey(up1), out)

        // Downlink: the previous key still opens what the server sealed before the acknowledgement.
        val previous = ring.receiveKey(102) ?: error("previous downlink key dropped too early")
        open(previous, inFlight)
        open(ring.receiveKey(202) ?: error("new downlink key missing"), seal(SendKey(down1)))

        // After the next update the epoch-0 key is gone.
        assertTrue(ring.update(VoiceKeys(2, material(301), material(302))))
        assertNull(ring.receiveKey(102))
        assertSame(ring.receiveKey(202), ring.receiveKey(202))
    }

    @Test
    fun voiceKeysParseOnlyWellFormedMaterial() {
        val key = Base64.getEncoder().encodeToString(bytes(32))
        val iv = Base64.getEncoder().encodeToString(bytes(12))
        fun voice(up: Any? = JSONObject().put("key_id", 1).put("key", key).put("iv", iv), cipher: Any = "AES-256-GCM", epoch: Any = 0) =
            JSONObject().put("cipher", cipher).put("epoch", epoch).put("up", up)
                .put("down", JSONObject().put("key_id", 3735928559L).put("key", key).put("iv", iv))

        val parsed = VoiceKeys.parse(voice())
        assertEquals(0L, parsed.epoch)
        assertEquals(1L, parsed.up.keyId)
        assertEquals(3735928559L, parsed.down.keyId)
        assertFalse("keys must never appear in logs", parsed.toString().contains(key) || parsed.up.toString().contains(key))

        val invalid = mapOf(
            "wrong cipher" to voice(cipher = "AES-128-GCM"),
            "negative epoch" to voice(epoch = -1),
            "fractional epoch" to voice(epoch = 1.5),
            "missing uplink" to voice(up = JSONObject.NULL),
            "zero key id" to voice(up = JSONObject().put("key_id", 0).put("key", key).put("iv", iv)),
            "key id above uint32" to voice(up = JSONObject().put("key_id", 4294967296L).put("key", key).put("iv", iv)),
            "boolean key id" to voice(up = JSONObject().put("key_id", true).put("key", key).put("iv", iv)),
            "string key id" to voice(up = JSONObject().put("key_id", "1").put("key", key).put("iv", iv)),
            "short key" to voice(up = JSONObject().put("key_id", 1).put("key", iv).put("iv", iv)),
            "long iv" to voice(up = JSONObject().put("key_id", 1).put("key", key).put("iv", key)),
            "not base64" to voice(up = JSONObject().put("key_id", 1).put("key", "!!!!").put("iv", iv)),
            "same key ids" to voice(up = JSONObject().put("key_id", 3735928559L).put("key", key).put("iv", iv)),
        )
        for ((name, json) in invalid) {
            try {
                VoiceKeys.parse(json)
                fail("$name accepted")
            } catch (e: IllegalArgumentException) {
                // expected
            }
        }
    }
}

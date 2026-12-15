package com.netvoice.app.protocol

import java.io.DataInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * NetVoice protocol 2 (normative spec: protocol/README.md). The JSON control frames travel inside TLS
 * ([com.netvoice.app.net.SecureChannel]); every UDP datagram is sealed with AES-256-GCM ([VoiceCrypto]).
 */
object Protocol {
    const val VERSION = 2
    /** Default server control port (5000 before 2026-12-09). The UDP voice port comes from `welcome.udp_port`. */
    const val TCP_PORT = 6000
    const val MAX_CLIENT_FRAME = 8192
    const val MAX_SERVER_FRAME = 65536

    const val SAMPLE_RATE = 16000
    const val FRAME_MS = 20
    const val FRAME_SAMPLES = 320
    const val FRAME_BYTES = 640

    const val MAGIC = 0x4E56
    const val UDP_VERSION = 2
    const val TYPE_REGISTER = 1
    const val TYPE_REGISTER_ACK = 2
    const val TYPE_AUDIO = 3
    /** Server → client: a new address must prove that it can read this connection's datagrams (§4.2). */
    const val TYPE_CHALLENGE = 4
    /** Client → server: the challenge returned from the challenged address. */
    const val TYPE_RESPONSE = 5
    /** Cleartext header (magic, version, type, key_id, packet_number), authenticated as associated data. */
    const val HEADER_SIZE = 16
    const val TAG_SIZE = 16
    /** Inner AUDIO header: speaker client_id, session_id, burst_id (uint32 each) and sequence (uint16). */
    const val AUDIO_INNER_HEADER = 14
    const val AUDIO_INNER_SIZE = AUDIO_INNER_HEADER + FRAME_BYTES
    const val ACK_INNER_SIZE = 8
    const val CHALLENGE_BYTES = 16
    /** Packet number of the REGISTER that started the challenge (uint64), then the random challenge. */
    const val CHALLENGE_INNER_SIZE = 8 + CHALLENGE_BYTES
    const val UDP_RECV_BUFFER = 2048

    const val CONNECT_TIMEOUT_MS = 5000
    /** TCP connect to completed TLS handshake and identity check (the server allows 10 s as well). */
    const val TLS_HANDSHAKE_TIMEOUT_MS = 10000
    const val HEARTBEAT_INTERVAL_MS = 5000L
    const val HEARTBEAT_TIMEOUT_MS = 15000L
    const val REGISTER_RETRY_MS = 1000L
    const val REGISTER_KEEPALIVE_MS = 5000L
    const val VOICE_STALE_MS = 15000L

    /** Size of the inner plaintext of [type], or -1 for an unknown type. */
    fun innerSize(type: Int): Int = when (type) {
        TYPE_REGISTER -> 0
        TYPE_REGISTER_ACK -> ACK_INNER_SIZE
        TYPE_AUDIO -> AUDIO_INNER_SIZE
        TYPE_CHALLENGE -> CHALLENGE_INNER_SIZE
        TYPE_RESPONSE -> CHALLENGE_BYTES
        else -> -1
    }

    /** Exact datagram size of [type] (32, 40, 686, 56 or 48 bytes), or -1 for an unknown type. */
    fun datagramSize(type: Int): Int = innerSize(type).let { if (it < 0) -1 else HEADER_SIZE + it + TAG_SIZE }
}

class PacketException(val reason: String) : Exception(reason)

/** The checked cleartext header of a protocol-2 datagram. [keyId] is a uint32, [packetNumber] a uint64 (signed here). */
class Header(val type: Int, val keyId: Long, val packetNumber: Long)

/** A decrypted AUDIO datagram: speaker, session, burst, sequence and 640 bytes of PCM. */
class Packet(
    val clientId: Long,
    val sessionId: Long,
    val burstId: Long,
    val sequence: Int,
    val payload: ByteArray,
)

/** Encodes and decodes the cleartext parts of UDP datagrams. All integer fields are big-endian. */
object PacketCodec {
    fun encodeHeader(out: ByteArray, type: Int, keyId: Long, packetNumber: Long) {
        ByteBuffer.wrap(out, 0, Protocol.HEADER_SIZE).order(ByteOrder.BIG_ENDIAN)
            .putShort(Protocol.MAGIC.toShort())
            .put(Protocol.UDP_VERSION.toByte())
            .put(type.toByte())
            .putInt(keyId.toInt())
            .putLong(packetNumber)
    }

    /** Checks the layout of a received datagram before any decryption (spec §4.1 step 1). */
    fun decodeHeader(data: ByteArray, length: Int = data.size): Header {
        if (length < Protocol.HEADER_SIZE) throw PacketException("truncated")
        val buffer = ByteBuffer.wrap(data, 0, length).order(ByteOrder.BIG_ENDIAN)
        val magic = buffer.short.toInt() and 0xFFFF
        val version = buffer.get().toInt() and 0xFF
        val type = buffer.get().toInt() and 0xFF
        val keyId = buffer.int.toLong() and 0xFFFFFFFFL
        val packetNumber = buffer.long
        if (magic != Protocol.MAGIC) throw PacketException("bad_magic")
        if (version != Protocol.UDP_VERSION) throw PacketException("bad_version")
        val expected = Protocol.datagramSize(type)
        if (expected < 0) throw PacketException("bad_type")
        if (length != expected) throw PacketException("bad_length")
        return Header(type, keyId, packetNumber)
    }

    /** Writes the 654-byte inner AUDIO plaintext into [out]. */
    fun encodeAudioInner(out: ByteArray, clientId: Long, sessionId: Long, burstId: Long, sequence: Int, pcm: ByteArray) {
        require(pcm.size >= Protocol.FRAME_BYTES && out.size >= Protocol.AUDIO_INNER_SIZE)
        ByteBuffer.wrap(out).order(ByteOrder.BIG_ENDIAN)
            .putInt(clientId.toInt())
            .putInt(sessionId.toInt())
            .putInt(burstId.toInt())
            .putShort(sequence.toShort())
        System.arraycopy(pcm, 0, out, Protocol.AUDIO_INNER_HEADER, Protocol.FRAME_BYTES)
    }

    fun decodeAudioInner(inner: ByteArray, length: Int = inner.size): Packet {
        if (length != Protocol.AUDIO_INNER_SIZE) throw PacketException("bad_length")
        val buffer = ByteBuffer.wrap(inner, 0, length).order(ByteOrder.BIG_ENDIAN)
        val clientId = buffer.int.toLong() and 0xFFFFFFFFL
        val sessionId = buffer.int.toLong() and 0xFFFFFFFFL
        val burstId = buffer.int.toLong() and 0xFFFFFFFFL
        val sequence = buffer.short.toInt() and 0xFFFF
        val payload = inner.copyOfRange(Protocol.AUDIO_INNER_HEADER, Protocol.AUDIO_INNER_SIZE)
        return Packet(clientId, sessionId, burstId, sequence, payload)
    }

    /** The REGISTER packet number that a REGISTER_ACK echoes. */
    fun decodeAckInner(inner: ByteArray, length: Int = inner.size): Long {
        if (length != Protocol.ACK_INNER_SIZE) throw PacketException("bad_length")
        return ByteBuffer.wrap(inner, 0, length).order(ByteOrder.BIG_ENDIAN).long
    }

    /** The REGISTER packet number that a CHALLENGE echoes; [challenge] receives its 16 challenge bytes. */
    fun decodeChallengeInner(inner: ByteArray, length: Int, challenge: ByteArray): Long {
        if (length != Protocol.CHALLENGE_INNER_SIZE || challenge.size != Protocol.CHALLENGE_BYTES) {
            throw PacketException("bad_length")
        }
        System.arraycopy(inner, 8, challenge, 0, Protocol.CHALLENGE_BYTES)
        return ByteBuffer.wrap(inner, 0, 8).order(ByteOrder.BIG_ENDIAN).long
    }
}

/** Length-prefixed (uint32 big-endian) UTF-8 JSON framing for the control channel (inside TLS). */
object Framing {
    fun encode(json: String, maxSize: Int = Protocol.MAX_CLIENT_FRAME): ByteArray {
        val body = json.toByteArray(Charsets.UTF_8)
        require(body.isNotEmpty() && body.size <= maxSize) { "frame of ${body.size} bytes exceeds $maxSize" }
        val out = ByteArray(4 + body.size)
        ByteBuffer.wrap(out).order(ByteOrder.BIG_ENDIAN).putInt(body.size)
        System.arraycopy(body, 0, out, 4, body.size)
        return out
    }

    /** Reads one frame body. [DataInputStream.readFully] handles partial reads. */
    fun read(input: DataInputStream, maxSize: Int = Protocol.MAX_SERVER_FRAME): String {
        val length = input.readInt()
        if (length < 1 || length > maxSize) throw IOException("invalid frame length $length")
        val body = ByteArray(length)
        input.readFully(body)
        return String(body, Charsets.UTF_8)
    }
}

object Validation {
    const val USERNAME_MAX = 24

    /** Returns the trimmed username if valid per spec §3.4, else null. The server remains authoritative. */
    fun username(raw: String): String? {
        val name = raw.trim()
        if (name.isEmpty() || name.length > USERNAME_MAX) return null
        return if (name.all { it.isLetterOrDigit() || it == ' ' || it == '.' || it == '_' || it == '-' }) name else null
    }

    /** Accepts a dotted-quad IPv4 literal only (no host names, no IPv6). */
    fun ipv4(raw: String): String? {
        val text = raw.trim()
        val parts = text.split('.')
        if (parts.size != 4) return null
        for (part in parts) {
            if (part.isEmpty() || part.length > 3 || !part.all { it in '0'..'9' }) return null
            if (part.length > 1 && part[0] == '0') return null
            if (part.toInt() > 255) return null
        }
        return text
    }
}

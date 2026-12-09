package com.netvoice.app.protocol

import java.io.DataInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** NetVoice protocol v1 (normative spec: protocol/README.md). */
object Protocol {
    const val VERSION = 1
    /** Default server control port (5000 before 2026-12-09). The UDP voice port comes from `welcome.udp_port`. */
    const val TCP_PORT = 6000
    const val MAX_CLIENT_FRAME = 8192
    const val MAX_SERVER_FRAME = 65536

    const val SAMPLE_RATE = 16000
    const val FRAME_MS = 20
    const val FRAME_SAMPLES = 320
    const val FRAME_BYTES = 640

    const val MAGIC = 0x4E56
    const val UDP_VERSION = 1
    const val TYPE_REGISTER = 1
    const val TYPE_REGISTER_ACK = 2
    const val TYPE_AUDIO = 3
    const val HEADER_SIZE = 20
    const val TOKEN_BYTES = 8
    const val UDP_RECV_BUFFER = 2048

    const val CONNECT_TIMEOUT_MS = 5000
    const val HEARTBEAT_INTERVAL_MS = 5000L
    const val HEARTBEAT_TIMEOUT_MS = 15000L
    const val REGISTER_RETRY_MS = 1000L
    const val REGISTER_KEEPALIVE_MS = 5000L
    const val VOICE_STALE_MS = 15000L

    fun payloadSize(type: Int): Int = when (type) {
        TYPE_REGISTER -> TOKEN_BYTES
        TYPE_REGISTER_ACK -> 0
        TYPE_AUDIO -> FRAME_BYTES
        else -> -1
    }
}

class PacketException(val reason: String) : Exception(reason)

class Packet(
    val type: Int,
    val clientId: Long,
    val sessionId: Long,
    val burstId: Long,
    val sequence: Int,
    val payload: ByteArray,
)

/** Encodes and decodes UDP datagrams. Header fields are big-endian; the PCM payload is passed through unchanged. */
object PacketCodec {
    fun encode(type: Int, clientId: Long, sessionId: Long, burstId: Long, sequence: Int, payload: ByteArray): ByteArray {
        val out = ByteArray(Protocol.HEADER_SIZE + payload.size)
        encodeInto(out, type, clientId, sessionId, burstId, sequence, payload, payload.size)
        return out
    }

    /** Writes a packet into [out] (which must hold header + [length] bytes) and returns the datagram length. */
    fun encodeInto(
        out: ByteArray, type: Int, clientId: Long, sessionId: Long, burstId: Long, sequence: Int,
        payload: ByteArray, length: Int,
    ): Int {
        val buffer = ByteBuffer.wrap(out).order(ByteOrder.BIG_ENDIAN)
        buffer.putShort(Protocol.MAGIC.toShort())
        buffer.put(Protocol.UDP_VERSION.toByte())
        buffer.put(type.toByte())
        buffer.putInt(clientId.toInt())
        buffer.putInt(sessionId.toInt())
        buffer.putInt(burstId.toInt())
        buffer.putShort(sequence.toShort())
        buffer.putShort(length.toShort())
        System.arraycopy(payload, 0, out, Protocol.HEADER_SIZE, length)
        return Protocol.HEADER_SIZE + length
    }

    fun decode(data: ByteArray, length: Int = data.size): Packet {
        if (length < Protocol.HEADER_SIZE) throw PacketException("truncated")
        val buffer = ByteBuffer.wrap(data, 0, length).order(ByteOrder.BIG_ENDIAN)
        val magic = buffer.short.toInt() and 0xFFFF
        val version = buffer.get().toInt() and 0xFF
        val type = buffer.get().toInt() and 0xFF
        val clientId = buffer.int.toLong() and 0xFFFFFFFFL
        val sessionId = buffer.int.toLong() and 0xFFFFFFFFL
        val burstId = buffer.int.toLong() and 0xFFFFFFFFL
        val sequence = buffer.short.toInt() and 0xFFFF
        val payloadLength = buffer.short.toInt() and 0xFFFF
        if (magic != Protocol.MAGIC) throw PacketException("bad_magic")
        if (version != Protocol.UDP_VERSION) throw PacketException("bad_version")
        val expected = Protocol.payloadSize(type)
        if (expected < 0) throw PacketException("bad_type")
        if (payloadLength != length - Protocol.HEADER_SIZE || payloadLength != expected) {
            throw PacketException("bad_length")
        }
        val payload = data.copyOfRange(Protocol.HEADER_SIZE, length)
        return Packet(type, clientId, sessionId, burstId, sequence, payload)
    }
}

/** Length-prefixed (uint32 big-endian) UTF-8 JSON framing for the TCP control channel. */
object Framing {
    fun encode(json: String, maxSize: Int = Protocol.MAX_CLIENT_FRAME): ByteArray {
        val body = json.toByteArray(Charsets.UTF_8)
        require(body.isNotEmpty() && body.size <= maxSize) { "frame of ${body.size} bytes exceeds $maxSize" }
        val out = ByteArray(4 + body.size)
        ByteBuffer.wrap(out).order(ByteOrder.BIG_ENDIAN).putInt(body.size)
        System.arraycopy(body, 0, out, 4, body.size)
        return out
    }

    /** Reads one frame body. [DataInputStream.readFully] handles partial TCP reads. */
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

    /** Returns the trimmed username if valid per spec §2.4, else null. The server remains authoritative. */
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

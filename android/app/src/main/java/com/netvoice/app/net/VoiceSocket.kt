package com.netvoice.app.net

import android.net.Network
import android.os.SystemClock
import android.util.Log
import com.netvoice.app.protocol.Packet
import com.netvoice.app.protocol.PacketCodec
import com.netvoice.app.protocol.PacketException
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.VoiceKeyRing
import com.netvoice.app.protocol.VoiceKeys
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import java.util.concurrent.atomic.AtomicLong

/**
 * UDP voice socket for protocol 2 (protocol/README.md §4). Every datagram is sealed with AES-256-GCM under the
 * connection's keys from `welcome.voice`. It registers the endpoint with authenticated REGISTER/REGISTER_ACK,
 * answers the server's endpoint CHALLENGE from this socket (so the server moves voice only to an address that
 * can read this connection's datagrams), sends audio, and delivers AUDIO only from the server's address and
 * port after the layout, key, limit, replay and authentication checks pass. There is no unencrypted mode.
 */
class VoiceSocket(
    serverHost: Inet4Address,
    private val serverPort: Int,
    private val clientId: Long,
    keys: VoiceKeys,
    network: Network,
    private val onFailure: (IOException) -> Unit,
    private val onAudio: (Packet) -> Unit,
) {
    private val server = InetSocketAddress(serverHost, serverPort)
    private val keyRing = VoiceKeyRing(keys)
    private val socket = DatagramSocket(null).apply {
        try {
            network.bindSocket(this)
            bind(InetSocketAddress(0))
        } catch (e: Exception) {
            close()
            throw e
        }
    }
    private val sendInner = ByteArray(Protocol.AUDIO_INNER_SIZE)
    private val sendBuffer = ByteArray(Protocol.datagramSize(Protocol.TYPE_AUDIO))
    private val sendPacket = DatagramPacket(sendBuffer, sendBuffer.size, server)
    private val challenge = ByteArray(Protocol.CHALLENGE_BYTES)
    private val responseBuffer = ByteArray(Protocol.datagramSize(Protocol.TYPE_RESPONSE))
    // Packet numbers of the most recent REGISTERs; a REGISTER_ACK must echo one of them.
    private val registers = LongArray(REGISTERS_REMEMBERED) { -1L }
    private var registerSlot = 0
    @Volatile private var running = true
    @Volatile var lastAckAt = 0L
        private set
    val sent = AtomicLong()
    val received = AtomicLong()
    val rejected = AtomicLong()
    val authFailed = AtomicLong()
    val replayed = AtomicLong()
    val challengesAnswered = AtomicLong()

    /** The key epoch in use (0 from `welcome`, +1 for each `voice_keys`). */
    val epoch: Long get() = keyRing.epoch

    fun start() {
        Thread({ receiveLoop() }, "nv-udp-recv").apply { isDaemon = true }.start()
        Thread({ registerLoop() }, "nv-udp-register").apply { isDaemon = true }.start()
    }

    /** True if an authentic REGISTER_ACK arrived within the last 15 s. */
    fun isRegistered(now: Long = SystemClock.elapsedRealtime()): Boolean =
        lastAckAt != 0L && now - lastAckAt < Protocol.VOICE_STALE_MS

    /** Installs the keys of a `voice_keys` message; false (nothing changed) unless they are the next epoch. */
    fun installKeys(next: VoiceKeys): Boolean = keyRing.update(next)

    /** Seals and sends one audio frame. Called only from the capture thread. */
    fun sendAudio(sessionId: Long, burstId: Long, sequence: Int, pcm: ByteArray) {
        if (!running) return
        val length = try {
            PacketCodec.encodeAudioInner(sendInner, clientId, sessionId, burstId, sequence, pcm)
            keyRing.seal(Protocol.TYPE_AUDIO, sendInner, Protocol.AUDIO_INNER_SIZE, sendBuffer)
        } catch (e: PacketException) {
            Log.w(TAG, "audio not sent: ${e.reason}")
            return
        } catch (e: GeneralSecurityException) {
            Log.w(TAG, "audio not sent: ${e.javaClass.simpleName}")
            return
        }
        sendPacket.setData(sendBuffer, 0, length)
        try {
            socket.send(sendPacket)
            sent.incrementAndGet()
        } catch (e: IOException) {
            Log.w(TAG, "audio send failed: ${e.message}")
        }
    }

    fun close() {
        running = false
        socket.close()
    }

    private fun registerLoop() {
        val buffer = ByteArray(Protocol.datagramSize(Protocol.TYPE_REGISTER))
        while (running) {
            try {
                val length = keyRing.seal(Protocol.TYPE_REGISTER, EMPTY, 0, buffer)
                remember(ByteBuffer.wrap(buffer, PACKET_NUMBER_OFFSET, 8).long)
                socket.send(DatagramPacket(buffer, length, server))
            } catch (e: PacketException) {
                Log.w(TAG, "register not sent: ${e.reason}")
            } catch (e: GeneralSecurityException) {
                Log.w(TAG, "register not sent: ${e.javaClass.simpleName}")
            } catch (e: IOException) {
                if (!running) return
                Log.w(TAG, "register send failed: ${e.message}")
            }
            val delay = if (isRegistered()) Protocol.REGISTER_KEEPALIVE_MS else Protocol.REGISTER_RETRY_MS
            try {
                Thread.sleep(delay)
            } catch (_: InterruptedException) {
                return
            }
        }
    }

    private fun receiveLoop() {
        val buffer = ByteArray(Protocol.UDP_RECV_BUFFER)
        val inner = ByteArray(Protocol.UDP_RECV_BUFFER)
        val datagram = DatagramPacket(buffer, buffer.size)
        while (running) {
            try {
                datagram.setData(buffer, 0, buffer.size)
                socket.receive(datagram)
            } catch (e: IOException) {
                if (running) onFailure(e)
                return
            }
            if (datagram.address != server.address || datagram.port != serverPort) {
                rejected.incrementAndGet()
                continue
            }
            val length = datagram.length
            try {
                val header = PacketCodec.decodeHeader(buffer, length)
                val key = keyRing.receiveKey(header.keyId) ?: throw PacketException("unknown_key")
                val opened = key.open(buffer, length, header.packetNumber, inner)
                when (header.type) {
                    Protocol.TYPE_REGISTER_ACK -> {
                        if (!echoesRegister(PacketCodec.decodeAckInner(inner, opened))) throw PacketException("bad_ack")
                        lastAckAt = SystemClock.elapsedRealtime()
                    }
                    Protocol.TYPE_CHALLENGE -> {
                        val echoed = PacketCodec.decodeChallengeInner(inner, opened, challenge)
                        if (!echoesRegister(echoed)) throw PacketException("bad_challenge")
                        answer(challenge)
                    }
                    Protocol.TYPE_AUDIO -> {
                        val packet = PacketCodec.decodeAudioInner(inner, opened)
                        received.incrementAndGet()
                        onAudio(packet)
                    }
                    else -> throw PacketException("bad_type") // REGISTER and RESPONSE only travel to the server
                }
            } catch (e: PacketException) {
                when (e.reason) {
                    "auth_failed" -> authFailed.incrementAndGet()
                    "replay" -> replayed.incrementAndGet()
                }
                rejected.incrementAndGet()
            }
        }
    }

    /** Returns the challenge to the server from this socket, sealed with the uplink key (receive thread only). */
    private fun answer(value: ByteArray) {
        try {
            val length = keyRing.seal(Protocol.TYPE_RESPONSE, value, value.size, responseBuffer)
            socket.send(DatagramPacket(responseBuffer, length, server))
            challengesAnswered.incrementAndGet()
        } catch (e: PacketException) {
            Log.w(TAG, "challenge not answered: ${e.reason}")
        } catch (e: GeneralSecurityException) {
            Log.w(TAG, "challenge not answered: ${e.javaClass.simpleName}")
        } catch (e: IOException) {
            if (running) Log.w(TAG, "challenge answer failed: ${e.message}")
        }
    }

    @Synchronized
    private fun remember(packetNumber: Long) {
        registers[registerSlot] = packetNumber
        registerSlot = (registerSlot + 1) % registers.size
    }

    @Synchronized
    private fun echoesRegister(packetNumber: Long): Boolean = packetNumber >= 0 && registers.any { it == packetNumber }

    private companion object {
        const val TAG = "NetVoiceUdp"
        const val REGISTERS_REMEMBERED = 8
        const val PACKET_NUMBER_OFFSET = 8
        val EMPTY = ByteArray(0)
    }
}

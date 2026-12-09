package com.netvoice.app.net

import android.net.Network
import android.os.SystemClock
import android.util.Log
import com.netvoice.app.protocol.Packet
import com.netvoice.app.protocol.PacketCodec
import com.netvoice.app.protocol.PacketException
import com.netvoice.app.protocol.Protocol
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.util.concurrent.atomic.AtomicLong

/**
 * UDP voice socket: registers the endpoint with REGISTER/REGISTER_ACK (spec §3.1), sends audio,
 * and delivers validated AUDIO datagrams that came from the server's address and port.
 */
class VoiceSocket(
    serverHost: Inet4Address,
    private val serverPort: Int,
    private val clientId: Long,
    private val token: ByteArray,
    network: Network,
    private val onFailure: (IOException) -> Unit,
    private val onAudio: (Packet) -> Unit,
) {
    private val server = InetSocketAddress(serverHost, serverPort)
    private val socket = DatagramSocket(null).apply {
        try {
            network.bindSocket(this)
            bind(InetSocketAddress(0))
        } catch (e: Exception) {
            close()
            throw e
        }
    }
    private val sendBuffer = ByteArray(Protocol.HEADER_SIZE + Protocol.FRAME_BYTES)
    private val sendPacket = DatagramPacket(sendBuffer, sendBuffer.size, server)
    @Volatile private var running = true
    @Volatile var lastAckAt = 0L
        private set
    val sent = AtomicLong()
    val received = AtomicLong()
    val rejected = AtomicLong()

    fun start() {
        Thread({ receiveLoop() }, "nv-udp-recv").apply { isDaemon = true }.start()
        Thread({ registerLoop() }, "nv-udp-register").apply { isDaemon = true }.start()
    }

    /** True if a REGISTER_ACK arrived within the last 15 s. */
    fun isRegistered(now: Long = SystemClock.elapsedRealtime()): Boolean =
        lastAckAt != 0L && now - lastAckAt < Protocol.VOICE_STALE_MS

    /** Sends one audio frame. Called only from the capture thread. */
    fun sendAudio(sessionId: Long, burstId: Long, sequence: Int, pcm: ByteArray) {
        if (!running) return
        val length = PacketCodec.encodeInto(
            sendBuffer, Protocol.TYPE_AUDIO, clientId, sessionId, burstId, sequence, pcm, Protocol.FRAME_BYTES,
        )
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
        var sequence = 0
        while (running) {
            val packet = PacketCodec.encode(Protocol.TYPE_REGISTER, clientId, 0, 0, sequence and 0xFFFF, token)
            try {
                socket.send(DatagramPacket(packet, packet.size, server))
            } catch (e: IOException) {
                if (!running) return
                Log.w(TAG, "register send failed: ${e.message}")
            }
            sequence++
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
            val packet = try {
                PacketCodec.decode(buffer, datagram.length)
            } catch (e: PacketException) {
                rejected.incrementAndGet()
                continue
            }
            when (packet.type) {
                Protocol.TYPE_REGISTER_ACK -> if (packet.clientId == clientId) {
                    lastAckAt = SystemClock.elapsedRealtime()
                }
                Protocol.TYPE_AUDIO -> {
                    received.incrementAndGet()
                    onAudio(packet)
                }
                else -> rejected.incrementAndGet()
            }
        }
    }

    private companion object {
        const val TAG = "NetVoiceUdp"
    }
}

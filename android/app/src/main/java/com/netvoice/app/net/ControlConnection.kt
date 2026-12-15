package com.netvoice.app.net

import android.net.Network
import com.netvoice.app.protocol.Framing
import com.netvoice.app.protocol.Protocol
import org.json.JSONException
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.IOException
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * One control connection: TCP, then TLS through [SecureChannel], then length-prefixed JSON frames inside TLS.
 * Nothing is sent before the TLS handshake and the server identity check have succeeded, and there is no
 * plaintext path. Callbacks run on this connection's I/O threads; the owner must hand them to its own thread.
 * After [close] or a failure, exactly one onClosed is delivered.
 */
class ControlConnection(
    val host: Inet4Address,
    private val port: Int,
    private val network: Network,
    private val secure: SecureChannel,
    private val listener: Listener,
) {
    interface Listener {
        /** TCP is connected and the TLS handshake is starting. */
        fun onSecuring(connection: ControlConnection)
        /** TLS is established and the server's identity verified; the connection may now send. */
        fun onConnected(connection: ControlConnection, session: SecureSession)
        fun onMessage(connection: ControlConnection, message: JSONObject)
        fun onClosed(connection: ControlConnection, error: Throwable?)
    }

    private val outbox = LinkedBlockingQueue<ByteArray>(OUTBOX_CAPACITY)
    private val closed = AtomicBoolean(false)
    private val reported = AtomicBoolean(false)
    @Volatile private var socket: Socket? = null

    fun start() {
        Thread({ runReader() }, "nv-tcp-read").apply { isDaemon = true }.start()
    }

    /** Queues a message. Returns false if the connection is closed or its queue is full. */
    fun send(message: JSONObject): Boolean {
        if (closed.get()) return false
        val frame = try {
            Framing.encode(message.toString())
        } catch (e: IllegalArgumentException) {
            return false
        }
        if (!outbox.offer(frame)) {
            fail(IOException("control send queue full"))
            return false
        }
        return true
    }

    /** Sends a final message (e.g. bye), then closes once it has been written. */
    fun finish(message: JSONObject) {
        if (closed.get()) return
        val frame = try {
            Framing.encode(message.toString())
        } catch (e: IllegalArgumentException) {
            null
        }
        if (frame == null || !outbox.offer(frame) || !outbox.offer(CLOSE_AFTER)) close()
    }

    fun close() {
        if (closed.compareAndSet(false, true)) {
            outbox.clear()
            outbox.offer(POISON)
            try {
                socket?.close()
            } catch (_: IOException) {
            }
        }
    }

    private fun fail(error: Throwable?) {
        close()
        if (reported.compareAndSet(false, true)) listener.onClosed(this, error)
    }

    private fun runReader() {
        try {
            Socket().use { raw ->
                socket = raw
                if (closed.get()) return@use
                network.bindSocket(raw)
                raw.tcpNoDelay = true
                raw.connect(InetSocketAddress(host, port), Protocol.CONNECT_TIMEOUT_MS)
                if (closed.get()) return@use
                listener.onSecuring(this)
                secure.handshake(raw, host, port).use { tls ->
                    socket = tls
                    if (closed.get()) return@use
                    Thread({ runWriter(tls) }, "nv-tcp-write").apply { isDaemon = true }.start()
                    listener.onConnected(this, SecureSession(tls.session.protocol, tls.session.cipherSuite))
                    val input = DataInputStream(BufferedInputStream(tls.getInputStream()))
                    while (!closed.get()) {
                        val body = Framing.read(input)
                        val message = try {
                            JSONObject(body)
                        } catch (e: JSONException) {
                            continue // ignore malformed server frames; framing is still intact
                        }
                        listener.onMessage(this, message)
                    }
                }
            }
            fail(null)
        } catch (e: Exception) {
            // An exception after a local close() is just the socket being shut; report it as a clean close.
            fail(if (closed.get()) null else e)
        }
    }

    private fun runWriter(s: Socket) {
        try {
            val output = s.getOutputStream()
            while (true) {
                val frame = outbox.poll(1, TimeUnit.SECONDS) ?: if (closed.get()) return else continue
                if (frame === POISON) return
                if (frame === CLOSE_AFTER) {
                    close()
                    return
                }
                output.write(frame)
                output.flush()
            }
        } catch (e: Exception) {
            fail(e)
        }
    }

    private companion object {
        const val OUTBOX_CAPACITY = 256
        val POISON = ByteArray(0)
        val CLOSE_AFTER = ByteArray(0)
    }
}

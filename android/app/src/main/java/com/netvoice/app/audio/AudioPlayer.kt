package com.netvoice.app.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Process
import android.os.SystemClock
import android.util.Log
import com.netvoice.app.protocol.Protocol
import java.util.concurrent.locks.LockSupport

internal interface PlaybackTrack {
    fun play()
    fun pauseAndFlush()
    fun write(frame: ByteArray): Int
    fun release()
}

/** Owns the platform output queue and serializes its writes with session and mute resets. */
internal class AudioPlayer(
    private val jitter: JitterBuffer,
    private val clock: () -> Long = SystemClock::elapsedRealtime,
    private val open: () -> PlaybackTrack = ::openAudioTrack,
) {
    private val outputLock = Any()
    @Volatile private var worker: Thread? = null
    private var output: PlaybackTrack? = null
    private var playing = false

    fun start() = synchronized(outputLock) {
        if (worker == null) {
            val thread = Thread(::loop, "nv-playback")
            worker = thread
            thread.start()
        }
    }

    fun stop() = synchronized(outputLock) {
        worker?.interrupt()
        worker = null
        resetLocked()
        output?.release()
        output = null
    }

    fun reset() = synchronized(outputLock) { resetLocked() }

    fun push(burst: Long, sequence: Int, frame: ByteArray, now: Long) {
        if (jitter.push(burst, sequence, frame, now)) LockSupport.unpark(worker)
    }

    private fun resetLocked() {
        jitter.reset()
        pauseAndFlush()
    }

    private fun pauseAndFlush() {
        if (!playing) return
        output?.pauseAndFlush()
        playing = false
    }

    private fun loop() {
        val thread = Thread.currentThread()
        try {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            val track = open()
            synchronized(outputLock) {
                if (worker !== thread) {
                    track.release()
                    return
                }
                output = track
            }
            while (worker === thread) {
                val delay = synchronized(outputLock) {
                    if (worker !== thread) return
                    val now = clock()
                    val frame = jitter.pop(now)
                    if (frame == null) {
                        val quiet = jitter.idleFor(now) > IDLE_PAUSE_MS
                        if (quiet) pauseAndFlush()
                        if (quiet) -1L else POLL_MS
                    } else {
                        if (!playing) {
                            track.play()
                            playing = true
                        }
                        val written = track.write(frame.data)
                        if (written < 0) {
                            Log.w(TAG, "AudioTrack write error $written")
                            POLL_MS
                        } else {
                            0L
                        }
                    }
                }
                if (delay < 0) LockSupport.park() else if (delay > 0) Thread.sleep(delay)
            }
        } catch (_: InterruptedException) {
        } catch (e: Exception) {
            Log.e(TAG, "AudioTrack playback failed", e)
        } finally {
            synchronized(outputLock) {
                if (worker === thread) {
                    worker = null
                    playing = false
                    output?.release()
                    output = null
                }
            }
        }
    }

    private companion object {
        const val TAG = "NetVoicePlayer"
        const val POLL_MS = 5L
        const val IDLE_PAUSE_MS = 1000L
    }
}

private fun openAudioTrack(): PlaybackTrack {
    val minBuffer = AudioTrack.getMinBufferSize(
        Protocol.SAMPLE_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT,
    )
    val track = AudioTrack.Builder()
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build(),
        )
        .setAudioFormat(
            AudioFormat.Builder()
                .setSampleRate(Protocol.SAMPLE_RATE)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .build(),
        )
        .setTransferMode(AudioTrack.MODE_STREAM)
        .setBufferSizeInBytes(maxOf(minBuffer, Protocol.FRAME_BYTES * 4))
        .build()
    return object : PlaybackTrack {
        override fun play() = track.play()
        override fun pauseAndFlush() {
            track.pause()
            track.flush()
        }
        override fun write(frame: ByteArray): Int = track.write(frame, 0, frame.size)
        override fun release() = track.release()
    }
}

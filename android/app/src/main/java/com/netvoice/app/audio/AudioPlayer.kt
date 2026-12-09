package com.netvoice.app.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.os.Process
import android.os.SystemClock
import android.util.Log
import com.netvoice.app.protocol.Protocol

/**
 * Streams frames from a [JitterBuffer] to an [AudioTrack] on a dedicated thread. Uses the media stream and
 * loudspeaker (not the earpiece) like a walkie-talkie. The track pauses after a second of silence.
 */
class AudioPlayer(private val jitter: JitterBuffer) {
    @Volatile private var running = false
    private var thread: Thread? = null

    fun start() {
        if (running) return
        running = true
        thread = Thread({ loop() }, "nv-playback").apply { start() }
    }

    fun stop() {
        running = false
        thread?.interrupt()
        thread?.join(500)
        thread = null
    }

    private fun loop() {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        val minBuffer = AudioTrack.getMinBufferSize(
            Protocol.SAMPLE_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT,
        )
        val track = try {
            AudioTrack.Builder()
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
        } catch (e: Exception) {
            Log.e(TAG, "AudioTrack creation failed", e)
            running = false
            return
        }
        var trackPlaying = false
        try {
            while (running) {
                val now = SystemClock.elapsedRealtime()
                val frame = jitter.pop(now)
                if (frame == null) {
                    if (trackPlaying && jitter.idleFor(now) > IDLE_PAUSE_MS) {
                        track.pause()
                        track.flush()
                        trackPlaying = false
                    }
                    Thread.sleep(POLL_MS)
                    continue
                }
                if (!trackPlaying) {
                    track.play()
                    trackPlaying = true
                }
                val written = track.write(frame.data, 0, frame.data.size)
                if (written < 0) {
                    Log.w(TAG, "AudioTrack write error $written")
                    Thread.sleep(POLL_MS)
                }
            }
        } catch (_: InterruptedException) {
        } finally {
            try {
                track.stop()
            } catch (_: IllegalStateException) {
            }
            track.release()
        }
    }

    private companion object {
        const val TAG = "NetVoicePlayer"
        const val POLL_MS = 5L
        const val IDLE_PAUSE_MS = 1000L
    }
}

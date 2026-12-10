package com.netvoice.app.audio

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Process
import android.util.Log
import com.netvoice.app.protocol.Protocol
import kotlin.math.abs
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * Captures 16 kHz mono PCM16 microphone audio in 20 ms (640-byte) frames on a dedicated thread.
 * The caller must hold RECORD_AUDIO before calling [start].
 */
class AudioCapture(
    private val startRecording: (AudioRecord) -> Boolean,
    private val onFrame: (frame: ByteArray, sequence: Int) -> Unit,
    private val onError: (String) -> Unit,
) {
    @Volatile private var running = false
    private var thread: Thread? = null
    @Volatile var framesCaptured = 0L
        private set

    @SuppressLint("MissingPermission") // checked by the caller; SecurityException handled below
    fun start(): Boolean {
        if (running) return true
        val minBuffer = AudioRecord.getMinBufferSize(
            Protocol.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuffer <= 0) {
            onError("Microphone does not support 16 kHz mono recording")
            return false
        }
        val bufferSize = maxOf(minBuffer, Protocol.FRAME_BYTES * 8)
        val preferred = preferredSource
        val fallback = if (preferred == MediaRecorder.AudioSource.MIC) {
            MediaRecorder.AudioSource.VOICE_COMMUNICATION
        } else {
            MediaRecorder.AudioSource.MIC
        }
        val record = try {
            open(preferred, bufferSize) ?: open(fallback, bufferSize)
        } catch (e: SecurityException) {
            onError("Microphone permission is required to talk")
            return false
        }
        if (record == null) {
            onError("Microphone is unavailable")
            return false
        }
        running = true
        framesCaptured = 0
        thread = Thread({ loop(record) }, "nv-capture").apply { start() }
        return true
    }

    /** Stops capture and waits for the final frame to be delivered. */
    fun stop() {
        running = false
        thread?.join(500)
        thread = null
    }

    @SuppressLint("MissingPermission")
    private fun open(source: Int, bufferSize: Int): AudioRecord? {
        val record = AudioRecord(
            source, Protocol.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, bufferSize,
        )
        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            return null
        }
        return record
    }

    private fun loop(record: AudioRecord) {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        var sequence = 0
        var peak = 0
        var sumSquares = 0.0
        var samples = 0L
        try {
            if (!running || !startRecording(record)) return
            if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                onError("Microphone is in use by another app")
                return
            }
            while (running) {
                val frame = ByteArray(Protocol.FRAME_BYTES)
                var filled = 0
                while (filled < frame.size && running) {
                    val n = record.read(frame, filled, frame.size - filled)
                    if (n < 0) {
                        onError("Microphone read failed ($n)")
                        return
                    }
                    filled += n
                }
                if (filled < frame.size) break // stopped mid-frame: drop the partial frame
                var i = 0
                while (i < frame.size) {
                    val s = (frame[i + 1].toInt() shl 8) or (frame[i].toInt() and 0xFF)
                    val v = s.toShort().toInt()
                    if (abs(v) > peak) peak = abs(v)
                    sumSquares += v.toDouble() * v
                    samples++
                    i += 2
                }
                onFrame(frame, sequence)
                sequence = (sequence + 1) and 0xFFFF
                framesCaptured++
            }
        } catch (e: IllegalStateException) {
            onError("Microphone error: ${e.message}")
        } finally {
            try {
                record.stop()
            } catch (_: IllegalStateException) {
            }
            val sourceName = if (record.audioSource == MediaRecorder.AudioSource.MIC) "MIC" else "VOICE_COMMUNICATION"
            record.release()
            val rms = if (samples > 0) sqrt(sumSquares / samples) else 0.0
            Log.i(TAG, "capture stopped after $framesCaptured frames source=$sourceName " +
                "rms=${dbfs(rms)} dBFS peak=${dbfs(peak.toDouble())} dBFS")
        }
    }

    companion object {
        private const val TAG = "NetVoiceCapture"

        /**
         * Microphone source. MIC by default (half-duplex push-to-talk needs no echo cancellation);
         * VOICE_COMMUNICATION is the fallback and can be selected for device diagnostics (see MainActivity).
         */
        @Volatile var preferredSource = MediaRecorder.AudioSource.MIC

        private fun dbfs(value: Double): String =
            if (value <= 0.0) "-inf" else "%.1f".format(20 * log10(value / 32768.0))
    }
}

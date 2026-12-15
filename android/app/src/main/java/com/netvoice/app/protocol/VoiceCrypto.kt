package com.netvoice.app.protocol

import org.json.JSONObject
import java.security.GeneralSecurityException
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * Protocol-2 voice protection (protocol/README.md §4, SECURITY_ARCHITECTURE.md §6.2), using the platform's
 * AES-256-GCM (javax.crypto; RFC 5116). The nonce is the key's IV XOR the 64-bit packet number (RFC 8446 §5.3)
 * and the 16-byte cleartext header is the associated data. Keys come from the server inside TLS, live only in
 * memory and are never logged. No cryptographic primitive is implemented here.
 */
object VoiceCrypto {
    const val CIPHER = "AES-256-GCM"
    const val KEY_BYTES = 32
    const val IV_BYTES = 12
    const val TAG_BITS = 128
    /** RFC 9001 §6.6 limits AES-GCM to 2^23 packets per key; no packet number at or above it is sent or accepted. */
    const val PACKET_LIMIT = 1L shl 23
    const val REPLAY_WINDOW = 128

    fun nonce(iv: ByteArray, packetNumber: Long): ByteArray {
        require(iv.size == IV_BYTES)
        val nonce = iv.copyOf()
        for (i in 0 until 8) {
            val at = IV_BYTES - 1 - i
            nonce[at] = (nonce[at].toInt() xor (packetNumber ushr (8 * i)).toInt()).toByte()
        }
        return nonce
    }

    /** A JSON integer (not a boolean, fraction or string) as a Long, else null. */
    internal fun integer(value: Any?): Long? = when (value) {
        is Int -> value.toLong()
        is Long -> value
        else -> null
    }
}

/** One direction's key, IV and key id, as sent by the server. [toString] never shows the secret parts. */
class KeyMaterial(val keyId: Long, key: ByteArray, iv: ByteArray) {
    internal val key: ByteArray = key.copyOf()
    internal val iv: ByteArray = iv.copyOf()

    init {
        require(keyId in 1..0xFFFFFFFFL) { "invalid key id" }
        require(key.size == VoiceCrypto.KEY_BYTES && iv.size == VoiceCrypto.IV_BYTES) { "invalid key or IV length" }
    }

    override fun toString(): String = "KeyMaterial(keyId=$keyId)"

    companion object {
        /** Parses `{"key_id":…,"key":base64,"iv":base64}`; throws IllegalArgumentException if anything is invalid. */
        fun parse(json: JSONObject?): KeyMaterial {
            requireNotNull(json) { "missing key material" }
            val keyId = VoiceCrypto.integer(json.opt("key_id")) ?: throw IllegalArgumentException("invalid key id")
            val key = base64(json.opt("key"))
            val iv = base64(json.opt("iv"))
            return KeyMaterial(keyId, key, iv)
        }

        private fun base64(value: Any?): ByteArray {
            require(value is String) { "key material must be base64 text" }
            return Base64.getDecoder().decode(value) // IllegalArgumentException on invalid characters
        }
    }
}

/** The keys of one epoch from `welcome.voice` or `voice_keys.voice`: uplink (client → server) and downlink. */
class VoiceKeys(val epoch: Long, val up: KeyMaterial, val down: KeyMaterial) {
    override fun toString(): String = "VoiceKeys(epoch=$epoch, up=${up.keyId}, down=${down.keyId})"

    companion object {
        fun parse(voice: JSONObject?): VoiceKeys {
            requireNotNull(voice) { "missing voice keys" }
            require(voice.opt("cipher") == VoiceCrypto.CIPHER) { "unsupported voice cipher" }
            val epoch = VoiceCrypto.integer(voice.opt("epoch"))?.takeIf { it in 0..0xFFFFFFFFL }
                ?: throw IllegalArgumentException("invalid epoch")
            val up = KeyMaterial.parse(voice.optJSONObject("up"))
            val down = KeyMaterial.parse(voice.optJSONObject("down"))
            require(up.keyId != down.keyId) { "uplink and downlink keys must differ" }
            return VoiceKeys(epoch, up, down)
        }
    }
}

/** Accepts each packet number at most once and nothing more than [size] - 1 below the highest accepted one. */
class ReplayWindow(private val size: Int = VoiceCrypto.REPLAY_WINDOW) {
    // Slot n % size holds the last accepted number that maps to it. Comparing by equality means slots left over
    // from numbers that fell out of the window never match a newer number, so nothing has to be cleared.
    private val accepted = LongArray(size) { -1L }
    var highest = -1L
        private set

    fun fresh(packetNumber: Long): Boolean =
        packetNumber > highest || (highest - packetNumber < size && accepted[slot(packetNumber)] != packetNumber)

    fun mark(packetNumber: Long) {
        accepted[slot(packetNumber)] = packetNumber
        if (packetNumber > highest) highest = packetNumber
    }

    private fun slot(packetNumber: Long): Int = (packetNumber % size).toInt()
}

/** Seals datagrams for one direction. Packet numbers start at 0 and are never reused under this key. */
class SendKey(material: KeyMaterial, private val limit: Long = VoiceCrypto.PACKET_LIMIT) {
    val keyId = material.keyId
    private val iv = material.iv.copyOf()
    private val key = SecretKeySpec(material.key, "AES")
    private val cipher: Cipher = Cipher.getInstance("AES/GCM/NoPadding")
    /** The next packet number to use. Only tests set it (to reproduce vectors); the app never rewinds it. */
    var nextPacketNumber = 0L
        @Synchronized internal set

    val exhausted: Boolean @Synchronized get() = nextPacketNumber >= limit

    /**
     * Writes the header and the sealed first [innerLength] bytes of [inner] into [out] and returns the datagram
     * length. A packet number is consumed even if sealing fails, so it can never be used twice.
     */
    @Synchronized
    fun seal(type: Int, inner: ByteArray, innerLength: Int, out: ByteArray): Int {
        if (nextPacketNumber >= limit) throw PacketException("key_exhausted")
        val packetNumber = nextPacketNumber++
        PacketCodec.encodeHeader(out, type, keyId, packetNumber)
        cipher.init(Cipher.ENCRYPT_MODE, key, GCMParameterSpec(VoiceCrypto.TAG_BITS, VoiceCrypto.nonce(iv, packetNumber)))
        cipher.updateAAD(out, 0, Protocol.HEADER_SIZE)
        return Protocol.HEADER_SIZE + cipher.doFinal(inner, 0, innerLength, out, Protocol.HEADER_SIZE)
    }
}

/** Opens datagrams for one direction: limit, replay check, authentication, then the replay window update. */
class ReceiveKey(material: KeyMaterial, private val limit: Long = VoiceCrypto.PACKET_LIMIT) {
    val keyId = material.keyId
    private val iv = material.iv.copyOf()
    private val key = SecretKeySpec(material.key, "AES")
    private val cipher: Cipher = Cipher.getInstance("AES/GCM/NoPadding")
    private val window = ReplayWindow()

    /**
     * Spec §4.1 steps 3–6 for a datagram whose layout [PacketCodec.decodeHeader] accepted. Writes the inner
     * plaintext into [out] and returns its length. A failed authentication leaves the replay window unchanged.
     */
    @Synchronized
    fun open(data: ByteArray, length: Int, packetNumber: Long, out: ByteArray): Int {
        if (packetNumber < 0 || packetNumber >= limit) throw PacketException("key_exhausted")
        if (!window.fresh(packetNumber)) throw PacketException("replay")
        val innerLength = try {
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(VoiceCrypto.TAG_BITS, VoiceCrypto.nonce(iv, packetNumber)))
            cipher.updateAAD(data, 0, Protocol.HEADER_SIZE)
            cipher.doFinal(data, Protocol.HEADER_SIZE, length - Protocol.HEADER_SIZE, out, 0)
        } catch (e: GeneralSecurityException) { // AEADBadTagException for a forged or modified datagram
            throw PacketException("auth_failed")
        }
        window.mark(packetNumber)
        return innerLength
    }
}

/**
 * The client's live voice keys: the current uplink key, the current downlink key and the previous downlink key,
 * kept for datagrams the server sealed before it saw `voice_keys_ack` (spec §4.4). Thread-safe.
 */
class VoiceKeyRing(keys: VoiceKeys, private val limit: Long = VoiceCrypto.PACKET_LIMIT) {
    @Volatile var epoch: Long = keys.epoch
        private set
    @Volatile private var up = SendKey(keys.up, limit)
    @Volatile private var down = ReceiveKey(keys.down, limit)
    @Volatile private var previousDown: ReceiveKey? = null

    /** Seals with the current uplink key; see [SendKey.seal]. */
    fun seal(type: Int, inner: ByteArray, innerLength: Int, out: ByteArray): Int = up.seal(type, inner, innerLength, out)

    /** The downlink key named by a datagram's key id, or null if it names no live key. */
    fun receiveKey(keyId: Long): ReceiveKey? {
        val current = down
        if (current.keyId == keyId) return current
        return previousDown?.takeIf { it.keyId == keyId }
    }

    /** Installs the keys of `voice_keys`. Returns false, changing nothing, unless they are the next epoch. */
    @Synchronized
    fun update(next: VoiceKeys): Boolean {
        if (next.epoch != epoch + 1) return false
        val newUp = SendKey(next.up, limit)
        val newDown = ReceiveKey(next.down, limit)
        previousDown = down
        down = newDown
        up = newUp
        epoch = next.epoch
        return true
    }
}

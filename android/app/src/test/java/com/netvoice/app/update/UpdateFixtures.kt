package com.netvoice.app.update

import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.IOException
import java.io.InputStream
import java.net.URL
import java.security.KeyPair
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.Base64

/** Throwaway keys and documents for updater tests. Every key is generated per run; none is a real release key. */
internal object UpdateFixtures {
    const val PRODUCTION_CERT = "c7f55711e3a1f34d2bf98b12bae987bb668279f414e00b214614b07711cb903c"
    const val DEBUG_CERT = "60afc2013edf2c3665ac12cc6a23887477c6281796717b24a77111b8d6add167"
    const val OTHER_CERT = "1111111111111111111111111111111111111111111111111111111111111111"
    const val RELEASES = "https://github.com/boyax18/NetVoice/releases"
    const val ASSET_HOST = "https://release-assets.githubusercontent.com/github-production-release-asset/9000001"

    val releaseKey: KeyPair by lazy { p256() }
    val strangerKey: KeyPair by lazy { p256() }

    fun p256(): KeyPair = KeyPairGenerator.getInstance("EC").run {
        initialize(ECGenParameterSpec("secp256r1"))
        generateKeyPair()
    }

    fun keyId(pair: KeyPair): String = sha256(pair.public.encoded).toHex()

    fun keyEntry(pair: KeyPair): String = "${keyId(pair)}:${Base64.getEncoder().encodeToString(pair.public.encoded)}"

    fun trust(vararg keys: KeyPair = arrayOf(releaseKey), certificates: String = PRODUCTION_CERT): TrustAnchors =
        TrustAnchors.parse(keys.joinToString(";") { keyEntry(it) }, certificates)

    fun metadataJson(
        versionCode: Long = 12,
        versionName: String = "1.4.1",
        tag: String = "v1.4.1",
        channel: String = UpdateConfig.STABLE,
        apkSize: Long = 4096,
        apkSha256: String = "ab".repeat(32),
        minSdk: Int = 26,
        cert: String = PRODUCTION_CERT,
        packageName: String = UpdateConfig.PACKAGE_NAME,
        apkUrl: String = "$RELEASES/download/$tag/netvoice.apk",
        notes: String = "Fixes and improvements.",
        edit: (JSONObject) -> Unit = {},
    ): ByteArray {
        val json = JSONObject()
            .put("schema_version", 1)
            .put("channel", channel)
            .put("package_name", packageName)
            .put("version_name", versionName)
            .put("version_code", versionCode)
            .put("min_sdk", minSdk)
            .put("apk_url", apkUrl)
            .put("apk_size", apkSize)
            .put("apk_sha256", apkSha256)
            .put("signing_cert_sha256", cert)
            .put("published_at", "2026-12-15T08:00:00Z")
            .put("release_notes", notes)
        edit(json)
        return json.toString().toByteArray(Charsets.UTF_8)
    }

    /** Detached signature in the documented `version.json.sig` format. */
    fun sign(metadata: ByteArray, key: KeyPair = releaseKey, keyIdOverride: String? = null): ByteArray {
        val der = Signature.getInstance("SHA256withECDSA").run {
            initSign(key.private as PrivateKey)
            update(metadata)
            sign()
        }
        return JSONObject()
            .put("format", MetadataSignature.FORMAT)
            .put("version", 1)
            .put("algorithm", MetadataSignature.ALGORITHM)
            .put("key_id", keyIdOverride ?: keyId(key))
            .put("signature", Base64.getEncoder().encodeToString(der))
            .toString().toByteArray(Charsets.UTF_8)
    }

    fun parse(metadata: ByteArray, channel: String = UpdateConfig.STABLE, trust: TrustAnchors = trust()): VersionMetadata =
        VersionMetadata.parse(metadata, channel, trust)
}

/** One scripted reply. [failAfter] makes the body throw after that many bytes (an interrupted connection). */
internal class FakeReply(
    val code: Int = 200,
    val body: ByteArray = ByteArray(0),
    val headers: Map<String, String> = emptyMap(),
    val contentLength: Long = body.size.toLong(),
    val failAfter: Int? = null,
    val openError: IOException? = null,
)

/** Scriptable [HttpTransport]: replies by exact URL and records every URL opened and every response closed. */
internal class FakeTransport(private val routes: Map<String, FakeReply>) : HttpTransport {
    val opened = mutableListOf<String>()
    var closed = 0
        private set

    override fun open(url: URL): HttpResponse {
        opened += url.toString()
        val reply = routes[url.toString()] ?: FakeReply(code = 404)
        reply.openError?.let { throw it }
        return object : HttpResponse {
            override val code = reply.code
            override val contentLength = reply.contentLength
            override val body: InputStream = reply.failAfter?.let { limit -> FailingStream(reply.body, limit) }
                ?: ByteArrayInputStream(reply.body)
            override fun header(name: String): String? = reply.headers.entries.firstOrNull { it.key.equals(name, true) }?.value
            override fun close() {
                closed++
            }
        }
    }

    companion object {
        fun redirect(to: String) = FakeReply(code = 302, headers = mapOf("Location" to to))

        /** A release published the way GitHub serves it: latest → tag → release-assets host. */
        fun release(tag: String, metadata: ByteArray, signature: ByteArray, extra: Map<String, FakeReply> = emptyMap()) =
            FakeTransport(
                mapOf(
                    "${UpdateFixtures.RELEASES}/latest/download/version.json" to
                        redirect("${UpdateFixtures.RELEASES}/download/$tag/version.json"),
                    "${UpdateFixtures.RELEASES}/download/$tag/version.json" to
                        redirect("${UpdateFixtures.ASSET_HOST}/meta-$tag?sp=r&sig=abc%2Fdef"),
                    "${UpdateFixtures.ASSET_HOST}/meta-$tag?sp=r&sig=abc%2Fdef" to FakeReply(body = metadata),
                    "${UpdateFixtures.RELEASES}/download/$tag/version.json.sig" to
                        redirect("${UpdateFixtures.ASSET_HOST}/sig-$tag?sp=r"),
                    "${UpdateFixtures.ASSET_HOST}/sig-$tag?sp=r" to FakeReply(body = signature),
                ) + extra,
            )
    }
}

private class FailingStream(private val data: ByteArray, private val limit: Int) : InputStream() {
    private var position = 0

    override fun read(): Int {
        if (position >= limit) throw IOException("connection reset")
        return if (position < data.size) data[position++].toInt() and 0xFF else -1
    }

    override fun read(b: ByteArray, off: Int, len: Int): Int {
        if (position >= limit) throw IOException("connection reset")
        if (position >= data.size) return -1
        val n = minOf(len, limit - position, data.size - position)
        System.arraycopy(data, position, b, off, n)
        position += n
        return n
    }
}

package com.netvoice.app.update

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

/**
 * Golden fixture produced by release/tools (releaselib.build_metadata + NetVoiceRelease.java sign) with a throwaway
 * P-256 key whose private half was discarded. Proves that what the release tool writes is exactly what the app accepts.
 */
class ReleaseToolFixtureTest {
    private fun resource(name: String): ByteArray =
        requireNotNull(javaClass.classLoader?.getResourceAsStream("update-fixture/$name")) { "missing fixture $name" }.readBytes()

    private val trust: TrustAnchors by lazy {
        val keys = String(resource("metadata-public-keys.txt")).lines()
            .map { it.substringBefore('#').trim() }.filter { it.isNotEmpty() }
            .joinToString(";") { line -> line.split(Regex("\\s+")).let { "${it[0]}:${it[1]}" } }
        TrustAnchors.parse(keys, UpdateFixtures.PRODUCTION_CERT)
    }

    @Test
    fun releaseToolOutputVerifiesInTheApp() {
        val release = UpdateChecker.verify(resource("version.json"), resource("version.json.sig"), trust, UpdateConfig.STABLE)
        val m = release.metadata
        assertEquals(12L, m.versionCode)
        assertEquals("1.4.1", m.versionName)
        assertEquals("https://github.com/boyax18/NetVoice/releases/download/v1.4.1/netvoice.apk", m.apkUrl)
        assertEquals(UpdateFixtures.PRODUCTION_CERT, m.signingCertSha256)
        assertEquals("v1.4.1", UrlPolicy.apkTag(m.apkUrl))
        assertEquals(java.time.Instant.parse("2026-12-15T08:00:00Z"), m.publishedAt)
    }

    @Test
    fun releaseToolSignatureCoversEveryByte() {
        val tampered = resource("version.json").copyOf().also { it[it.size - 2] = 'X'.code.toByte() }
        val e = assertThrows(UpdateException::class.java) { MetadataSignature.verify(tampered, resource("version.json.sig"), trust) }
        assertEquals(FailureKind.BAD_SIGNATURE, e.kind)
    }
}

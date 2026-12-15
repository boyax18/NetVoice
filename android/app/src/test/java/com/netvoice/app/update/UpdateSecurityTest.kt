package com.netvoice.app.update

import com.netvoice.app.update.UpdateFixtures.PRODUCTION_CERT
import com.netvoice.app.update.UpdateFixtures.RELEASES
import com.netvoice.app.update.UpdateFixtures.metadataJson
import com.netvoice.app.update.UpdateFixtures.parse
import com.netvoice.app.update.UpdateFixtures.releaseKey
import com.netvoice.app.update.UpdateFixtures.sign
import com.netvoice.app.update.UpdateFixtures.strangerKey
import com.netvoice.app.update.UpdateFixtures.trust
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.URL
import java.security.KeyPairGenerator
import java.security.spec.ECGenParameterSpec
import java.util.Base64

private fun expectFailure(kind: FailureKind, block: () -> Unit) {
    val e = assertThrows(UpdateException::class.java) { block() }
    assertEquals(e.message, kind, e.kind)
}

class UrlPolicyTest {
    @Test
    fun onlyThisRepositorysGithubReleaseHopsAreApproved() {
        assertTrue(UrlPolicy.isApprovedHop(URL("$RELEASES/latest/download/version.json")))
        assertTrue(UrlPolicy.isApprovedHop(URL("https://github.com/BOYAX18/netvoice/releases/download/v1.4.0/version.json")))
        assertTrue(UrlPolicy.isApprovedHop(URL("https://release-assets.githubusercontent.com/github-production-release-asset/1/x?sp=r")))
        assertTrue(UrlPolicy.isApprovedHop(URL("https://objects.githubusercontent.com/github-production-release-asset-2e65be/1/x")))

        listOf(
            "http://github.com/boyax18/NetVoice/releases/download/v1.4.0/version.json", // not HTTPS
            "https://github.com/someone/NetVoice/releases/download/v1.4.0/version.json", // other owner
            "https://github.com/boyax18/Other/releases/download/v1.4.0/version.json", // other repository
            "https://github.com/boyax18/NetVoice/archive/main.zip", // not a release
            "https://github.com.evil.example/boyax18/NetVoice/releases/download/v1/version.json",
            "https://evil.example/github-production-release-asset/1/x",
            "https://user@github.com/boyax18/NetVoice/releases/download/v1/version.json", // credentials
            "https://github.com:8443/boyax18/NetVoice/releases/download/v1/version.json", // unusual port
            "https://github.com/boyax18/NetVoice/releases/download/../../x/version.json", // traversal
            "https://github.com/boyax18/NetVoice/releases/download/v1%2F..%2F/version.json", // encoded traversal
            "https://release-assets.githubusercontent.com/other-path/1/x",
            "https://192.168.100.46/boyax18/NetVoice/releases/download/v1/version.json", // never the LAN server
        ).forEach { assertFalse(it, UrlPolicy.isApprovedHop(URL(it))) }
    }

    @Test
    fun signedApkLocationMustBeThisRepositorysTaggedNetvoiceApk() {
        assertTrue(UrlPolicy.isOfficialApkUrl("$RELEASES/download/v1.4.0/netvoice.apk"))
        assertEquals("v1.4.0", UrlPolicy.apkTag("$RELEASES/download/v1.4.0/netvoice.apk"))
        assertEquals("update-test", UrlPolicy.apkTag("$RELEASES/download/update-test/netvoice.apk"))
        listOf(
            "$RELEASES/latest/download/netvoice.apk", // not version-specific
            "$RELEASES/download/v1.4.0/NetVoice.apk", // official name is lowercase
            "$RELEASES/download/v1.4.0/netvoice.apk?x=1",
            "$RELEASES/download/v1.4.0/netvoice.apk#frag",
            "http://github.com/boyax18/NetVoice/releases/download/v1.4.0/netvoice.apk",
            "https://github.com/someone/NetVoice/releases/download/v1.4.0/netvoice.apk",
            "https://release-assets.githubusercontent.com/github-production-release-asset/1/netvoice.apk",
            "not a url",
        ).forEach { assertFalse(it, UrlPolicy.isOfficialApkUrl(it)) }
    }

    @Test
    fun tagIsReadOnlyFromVersionSpecificHops() {
        assertNull(UrlPolicy.tagOf(URL("$RELEASES/latest/download/version.json")))
        assertEquals("v1.4.0", UrlPolicy.tagOf(URL("$RELEASES/download/v1.4.0/version.json")))
        assertNull(UrlPolicy.tagOf(URL("https://release-assets.githubusercontent.com/github-production-release-asset/1/x")))
    }

    @Test
    fun channelsUseFixedGithubLocations() {
        assertEquals("$RELEASES/latest/download/version.json", UpdateConfig.metadataUrl(UpdateConfig.STABLE).toString())
        assertEquals("$RELEASES/download/update-test/version.json", UpdateConfig.metadataUrl(UpdateConfig.TEST).toString())
        expectFailure(FailureKind.NOT_CONFIGURED) { UpdateConfig.metadataUrl("beta") }
        assertEquals("netvoice.apk", UpdateConfig.APK_NAME)
    }
}

class TrustAndSignatureTest {
    private val metadata = metadataJson()

    @Test
    fun keyIdIsSha256OfSubjectPublicKeyInfo() {
        val anchors = trust()
        assertTrue(anchors.configured)
        assertEquals(setOf(UpdateFixtures.keyId(releaseKey)), anchors.metadataKeys.keys)
        assertEquals(setOf(PRODUCTION_CERT), anchors.apkCertificates)
    }

    @Test
    fun malformedOrNonP256AnchorsAreRefused() {
        val der = releaseKey.public.encoded
        val wrongId = "00".repeat(32) + ":" + Base64.getEncoder().encodeToString(der)
        assertThrows(IllegalArgumentException::class.java) { TrustAnchors.parse(wrongId, PRODUCTION_CERT) }
        assertThrows(IllegalArgumentException::class.java) { TrustAnchors.parse(UpdateFixtures.keyEntry(releaseKey), "xyz") }

        val p384 = KeyPairGenerator.getInstance("EC").run { initialize(ECGenParameterSpec("secp384r1")); generateKeyPair() }
        assertThrows(IllegalArgumentException::class.java) { TrustAnchors.parse(UpdateFixtures.keyEntry(p384), PRODUCTION_CERT) }
        val rsa = KeyPairGenerator.getInstance("RSA").run { initialize(2048); generateKeyPair() }
        assertThrows(IllegalArgumentException::class.java) { TrustAnchors.parse(UpdateFixtures.keyEntry(rsa), PRODUCTION_CERT) }
        assertFalse(TrustAnchors.parse("", "").configured)
    }

    @Test
    fun validSignatureVerifies() {
        MetadataSignature.verify(metadata, sign(metadata), trust())
    }

    @Test
    fun anyChangeToTheSignedBytesIsRejected() {
        val signature = sign(metadata)
        val tampered = String(metadata).replace("\"version_code\":12", "\"version_code\":99").toByteArray()
        assertFalse(tampered.contentEquals(metadata))
        expectFailure(FailureKind.BAD_SIGNATURE) { MetadataSignature.verify(tampered, signature, trust()) }
        expectFailure(FailureKind.BAD_SIGNATURE) { MetadataSignature.verify(metadata + ' '.code.toByte(), signature, trust()) }
    }

    @Test
    fun signaturesFromUntrustedKeysAreRejected() {
        expectFailure(FailureKind.UNTRUSTED_KEY) { MetadataSignature.verify(metadata, sign(metadata, strangerKey), trust()) }
        // A stranger's signature presented under the trusted key id still fails cryptographically.
        val forged = sign(metadata, strangerKey, keyIdOverride = UpdateFixtures.keyId(releaseKey))
        expectFailure(FailureKind.BAD_SIGNATURE) { MetadataSignature.verify(metadata, forged, trust()) }
        // Rotation: both keys trusted.
        MetadataSignature.verify(metadata, sign(metadata, strangerKey), trust(releaseKey, strangerKey))
    }

    @Test
    fun malformedSignatureFilesAreRejected() {
        fun variant(edit: (org.json.JSONObject) -> Unit) =
            org.json.JSONObject(String(sign(metadata))).also(edit).toString()
        listOf(
            "not json",
            variant { it.put("format", "other-format") },
            variant { it.put("version", 2) },
            variant { it.put("algorithm", "RSA_SHA256") },
            variant { it.put("signature", "!!!") },
            variant { it.put("signature", "") },
            variant { it.put("signature", "A".repeat(200)) },
            variant { it.remove("signature") },
            variant { it.remove("key_id") },
        ).forEach { variant ->
            val e = assertThrows(variant, UpdateException::class.java) { MetadataSignature.verify(metadata, variant.toByteArray(), trust()) }
            assertEquals(variant, FailureKind.BAD_SIGNATURE, e.kind)
        }
    }

    @Test
    fun noTrustedKeysMeansNotConfigured() {
        expectFailure(FailureKind.NOT_CONFIGURED) {
            MetadataSignature.verify(metadata, sign(metadata), TrustAnchors(emptyMap(), setOf(PRODUCTION_CERT)))
        }
    }
}

class VersionMetadataTest {
    @Test
    fun validStableMetadataParses() {
        val m = parse(metadataJson())
        assertEquals(12L, m.versionCode)
        assertEquals("1.4.1", m.versionName)
        assertEquals("$RELEASES/download/v1.4.1/netvoice.apk", m.apkUrl)
        assertEquals(PRODUCTION_CERT, m.signingCertSha256)
        assertEquals(26, m.minSdk)
    }

    @Test
    fun channelsAreIsolated() {
        expectFailure(FailureKind.INVALID_METADATA) {
            parse(metadataJson(channel = UpdateConfig.TEST, versionName = "1.4.0-test.2", tag = "update-test"))
        }
        expectFailure(FailureKind.INVALID_METADATA) { parse(metadataJson(), channel = UpdateConfig.TEST) }
        // Stable releases never carry a prerelease suffix.
        expectFailure(FailureKind.INVALID_METADATA) { parse(metadataJson(versionName = "1.4.1-test.1")) }
        val test = parse(metadataJson(channel = UpdateConfig.TEST, versionName = "1.4.0-test.2", tag = "update-test"), UpdateConfig.TEST)
        assertEquals("1.4.0-test.2", test.versionName)
    }

    @Test
    fun wrongPackageIsRejected() {
        expectFailure(FailureKind.WRONG_PACKAGE) { parse(metadataJson(packageName = "com.example.fake")) }
    }

    @Test
    fun apkMustComeFromThisRepository() {
        expectFailure(FailureKind.UNAPPROVED_SOURCE) { parse(metadataJson(apkUrl = "https://evil.example/netvoice.apk")) }
        expectFailure(FailureKind.UNAPPROVED_SOURCE) {
            parse(metadataJson(apkUrl = "https://github.com/someone/NetVoice/releases/download/v1.4.1/netvoice.apk"))
        }
    }

    @Test
    fun unapprovedSigningCertificateIsRejected() {
        expectFailure(FailureKind.UNTRUSTED_SIGNER) { parse(metadataJson(cert = UpdateFixtures.DEBUG_CERT)) }
    }

    @Test
    fun malformedFieldsAreRejected() {
        val cases = mapOf<String, (org.json.JSONObject) -> Unit>(
            "missing version" to { it.remove("version_code") },
            "string version" to { it.put("version_code", "12") },
            "fractional version" to { it.put("version_code", 12.5) },
            "zero version" to { it.put("version_code", 0) },
            "bad name" to { it.put("version_name", "1.4") },
            "bad sha" to { it.put("apk_sha256", "XYZ") },
            "bad cert" to { it.put("signing_cert_sha256", "ab") },
            "bad date" to { it.put("published_at", "yesterday") },
            "zero size" to { it.put("apk_size", 0) },
            "bad min sdk" to { it.put("min_sdk", 0) },
            "long notes" to { it.put("release_notes", "x".repeat(UpdateConfig.MAX_RELEASE_NOTES + 1)) },
        )
        cases.forEach { (name, edit) ->
            val e = assertThrows(name, UpdateException::class.java) { parse(metadataJson(edit = edit)) }
            assertEquals(name, FailureKind.INVALID_METADATA, e.kind)
        }
        expectFailure(FailureKind.INVALID_METADATA) { parse("[]".toByteArray()) }
        expectFailure(FailureKind.UNSUPPORTED_METADATA) { parse(metadataJson(edit = { it.put("schema_version", 2) })) }
        expectFailure(FailureKind.TOO_LARGE) { parse(metadataJson(apkSize = UpdateConfig.MAX_APK_BYTES + 1)) }
    }

    @Test
    fun versionCodesAreComparedNumericallyAndNeverDowngrade() {
        val m = parse(metadataJson(versionCode = 12, versionName = "1.4.1"))
        assertTrue(UpdateChecker.classify(m, 11, 37) is CheckResult.Available)
        assertTrue(UpdateChecker.classify(m, 12, 37) is CheckResult.UpToDate)
        assertTrue(UpdateChecker.classify(m, 13, 37) is CheckResult.UpToDate)
        // "1.10.0" > "1.9.0" numerically even though it sorts lower as text; only versionCode decides.
        val tenth = parse(metadataJson(versionCode = 100, versionName = "1.10.0", tag = "v1.10.0"))
        assertTrue(UpdateChecker.classify(tenth, 99, 37) is CheckResult.Available)
    }

    @Test
    fun androidCompatibilityIsChecked() {
        val m = parse(metadataJson(minSdk = 38))
        assertTrue(UpdateChecker.classify(m, 11, 37) is CheckResult.Unsupported)
        assertTrue(UpdateChecker.classify(m, 11, 38) is CheckResult.Available)
    }
}

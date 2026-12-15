package com.netvoice.app.update

import com.netvoice.app.update.FakeTransport.Companion.redirect
import com.netvoice.app.update.UpdateFixtures.ASSET_HOST
import com.netvoice.app.update.UpdateFixtures.RELEASES
import com.netvoice.app.update.UpdateFixtures.metadataJson
import com.netvoice.app.update.UpdateFixtures.parse
import com.netvoice.app.update.UpdateFixtures.sign
import com.netvoice.app.update.UpdateFixtures.strangerKey
import com.netvoice.app.update.UpdateFixtures.trust
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.security.MessageDigest
import javax.net.ssl.SSLHandshakeException

private fun failure(block: () -> Unit): UpdateException = assertThrows(UpdateException::class.java) { block() }

class UpdateHttpTest {
    private val start = URL("$RELEASES/latest/download/version.json")

    @Test
    fun followsApprovedRedirectsAndRecordsHops() {
        val transport = FakeTransport.release("v1.4.1", "meta".toByteArray(), "sig".toByteArray())
        val fetched = UpdateHttp(transport).fetch(start, 1024, FailureKind.NO_RELEASE)
        assertEquals("meta", String(fetched.bytes))
        assertEquals(3, fetched.hops.size)
        assertEquals(3, transport.closed) // both redirect responses and the body response are closed
    }

    @Test
    fun redirectToAnUnapprovedHostIsBlockedBeforeConnecting() {
        val transport = FakeTransport(mapOf(start.toString() to redirect("https://evil.example/netvoice.apk")))
        assertEquals(FailureKind.UNAPPROVED_SOURCE, failure { UpdateHttp(transport).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
        assertEquals(listOf(start.toString()), transport.opened)
    }

    @Test
    fun redirectToHttpOrAnotherRepositoryIsBlocked() {
        listOf(
            "http://github.com/boyax18/NetVoice/releases/download/v1/version.json",
            "https://github.com/attacker/NetVoice/releases/download/v1/version.json",
            "//evil.example/x",
        ).forEach { location ->
            val transport = FakeTransport(mapOf(start.toString() to redirect(location)))
            assertEquals(location, FailureKind.UNAPPROVED_SOURCE, failure { UpdateHttp(transport).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
        }
        val missingLocation = FakeTransport(mapOf(start.toString() to FakeReply(code = 302)))
        assertEquals(FailureKind.UNAPPROVED_SOURCE, failure { UpdateHttp(missingLocation).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
    }

    @Test
    fun redirectLoopsStop() {
        val loop = "$RELEASES/download/loop/version.json"
        val transport = FakeTransport(mapOf(start.toString() to redirect(loop), loop to redirect(loop)))
        assertEquals(FailureKind.UNAPPROVED_SOURCE, failure { UpdateHttp(transport).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
        assertEquals(UpdateConfig.MAX_REDIRECTS + 1, transport.opened.size)
    }

    @Test
    fun githubFailuresAndRateLimitsAreClassified() {
        fun statusOf(reply: FakeReply, missing: FailureKind = FailureKind.NO_RELEASE) =
            failure { UpdateHttp(FakeTransport(mapOf(start.toString() to reply))).fetch(start, 1024, missing) }
        assertEquals(FailureKind.NO_RELEASE, statusOf(FakeReply(code = 404)).kind)
        assertEquals(FailureKind.MISSING_ASSET, statusOf(FakeReply(code = 410), FailureKind.MISSING_ASSET).kind)
        val limited = statusOf(FakeReply(code = 429, headers = mapOf("Retry-After" to "120")))
        assertEquals(FailureKind.RATE_LIMITED, limited.kind)
        assertEquals(120L, limited.retryAfterSeconds)
        assertEquals(FailureKind.RATE_LIMITED, statusOf(FakeReply(code = 403, headers = mapOf("X-RateLimit-Remaining" to "0"))).kind)
        assertEquals(FailureKind.HTTP_ERROR, statusOf(FakeReply(code = 403)).kind)
        assertEquals(FailureKind.SERVER_ERROR, statusOf(FakeReply(code = 502)).kind)
        assertTrue(FailureKind.RATE_LIMITED.retryable && FailureKind.SERVER_ERROR.retryable)
        assertFalse(FailureKind.BAD_SIGNATURE.retryable)
    }

    @Test
    fun networkUnavailabilityIsClassified() {
        fun kindOf(error: java.io.IOException) =
            failure { UpdateHttp(FakeTransport(mapOf(start.toString() to FakeReply(openError = error)))).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind
        assertEquals(FailureKind.NO_INTERNET, kindOf(UnknownHostException("github.com")))
        assertEquals(FailureKind.NO_INTERNET, kindOf(ConnectException("refused")))
        assertEquals(FailureKind.TIMEOUT, kindOf(SocketTimeoutException("slow")))
        assertEquals(FailureKind.SECURE_CONNECTION, kindOf(SSLHandshakeException("captive portal certificate")))
        assertEquals(FailureGroup.OFFLINE, FailureKind.NO_INTERNET.group)
    }

    @Test
    fun oversizedResponsesAreRefused() {
        val big = FakeTransport(mapOf(start.toString() to FakeReply(body = ByteArray(2048))))
        assertEquals(FailureKind.TOO_LARGE, failure { UpdateHttp(big).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
        val lying = FakeTransport(mapOf(start.toString() to FakeReply(body = ByteArray(2048), contentLength = -1)))
        assertEquals(FailureKind.TOO_LARGE, failure { UpdateHttp(lying).fetch(start, 1024, FailureKind.NO_RELEASE) }.kind)
    }
}

class UpdateCheckerTest {
    private fun checker(transport: FakeTransport, anchors: TrustAnchors = trust(), channel: String = UpdateConfig.STABLE) =
        UpdateChecker(UpdateHttp(transport), anchors, channel)

    @Test
    fun newerSignedReleaseIsAvailableWithoutAnyNetVoiceServer() {
        val metadata = metadataJson()
        val transport = FakeTransport.release("v1.4.1", metadata, sign(metadata))
        val (result, release) = checker(transport).check(installedVersionCode = 11, deviceSdk = 37)
        assertTrue(result is CheckResult.Available)
        assertEquals(12L, result.latest.versionCode)
        assertArrayEquals(metadata, release.metadataBytes)
        // Only GitHub release hosts are contacted, and the signature comes from the same tagged release.
        assertTrue(transport.opened.all { it.startsWith("https://github.com/boyax18/NetVoice/releases/") || it.startsWith(ASSET_HOST) })
        assertTrue(transport.opened.contains("$RELEASES/download/v1.4.1/version.json.sig"))
    }

    @Test
    fun sameOrOlderReleaseIsUpToDate() {
        val metadata = metadataJson(versionCode = 11, versionName = "1.4.0", tag = "v1.4.0")
        val (result, _) = checker(FakeTransport.release("v1.4.0", metadata, sign(metadata))).check(11, 37)
        assertTrue(result is CheckResult.UpToDate)
    }

    @Test
    fun tamperedOrUntrustedMetadataIsRejected() {
        val metadata = metadataJson()
        val tampered = String(metadata).replace("Fixes", "Malware").toByteArray()
        assertEquals(FailureKind.BAD_SIGNATURE, failure { checker(FakeTransport.release("v1.4.1", tampered, sign(metadata))).check(11, 37) }.kind)
        assertEquals(
            FailureKind.UNTRUSTED_KEY,
            failure { checker(FakeTransport.release("v1.4.1", metadata, sign(metadata, strangerKey))).check(11, 37) }.kind,
        )
    }

    @Test
    fun metadataMustDescribeTheReleaseItCameFrom() {
        // Correctly signed metadata for v1.4.2 replayed under the v1.4.1 tag.
        val metadata = metadataJson(tag = "v1.4.2")
        assertEquals(FailureKind.INVALID_METADATA, failure { checker(FakeTransport.release("v1.4.1", metadata, sign(metadata))).check(11, 37) }.kind)
    }

    @Test
    fun missingReleaseOrSignatureIsReported() {
        assertEquals(FailureKind.NO_RELEASE, failure { checker(FakeTransport(emptyMap())).check(11, 37) }.kind)
        val metadata = metadataJson()
        val noSignature = FakeTransport.release(
            "v1.4.1", metadata, sign(metadata),
            extra = mapOf("$RELEASES/download/v1.4.1/version.json.sig" to FakeReply(code = 404)),
        )
        assertEquals(FailureKind.MISSING_ASSET, failure { checker(noSignature).check(11, 37) }.kind)
    }

    @Test
    fun prereleaseTestMetadataNeverReachesStableBuilds() {
        val testMetadata = metadataJson(channel = UpdateConfig.TEST, versionName = "1.4.0-test.2", tag = "v1.4.1")
        assertEquals(
            FailureKind.INVALID_METADATA,
            failure { checker(FakeTransport.release("v1.4.1", testMetadata, sign(testMetadata))).check(11, 37) }.kind,
        )
    }

    @Test
    fun testChannelReadsOnlyTheUpdateTestPrerelease() {
        val metadata = metadataJson(channel = UpdateConfig.TEST, versionName = "1.4.0-test.2", versionCode = 10, tag = "update-test")
        val transport = FakeTransport(
            mapOf(
                "$RELEASES/download/update-test/version.json" to redirect("$ASSET_HOST/t-meta"),
                "$ASSET_HOST/t-meta" to FakeReply(body = metadata),
                "$RELEASES/download/update-test/version.json.sig" to redirect("$ASSET_HOST/t-sig"),
                "$ASSET_HOST/t-sig" to FakeReply(body = sign(metadata)),
            ),
        )
        val (result, _) = checker(transport, channel = UpdateConfig.TEST).check(9, 37)
        assertTrue(result is CheckResult.Available)
        assertFalse(transport.opened.any { it.contains("/latest/") })
    }

    @Test
    fun buildWithoutTrustAnchorsNeverContactsTheNetwork() {
        val transport = FakeTransport(emptyMap())
        assertEquals(FailureKind.NOT_CONFIGURED, failure { checker(transport, TrustAnchors(emptyMap(), emptySet())).check(11, 37) }.kind)
        assertTrue(transport.opened.isEmpty())
    }
}

class ApkDownloaderTest {
    @get:Rule val folder = TemporaryFolder()

    private val apk = ByteArray(200_000) { (it * 31 % 251).toByte() }
    private val sha = MessageDigest.getInstance("SHA-256").digest(apk).toHex()
    private val url = "$RELEASES/download/v1.4.1/netvoice.apk"

    private fun metadata(size: Long = apk.size.toLong(), checksum: String = sha) =
        parse(metadataJson(apkSize = size, apkSha256 = checksum))

    private fun transport(reply: FakeReply) = FakeTransport(mapOf(url to redirect("$ASSET_HOST/apk?sp=r"), "$ASSET_HOST/apk?sp=r" to reply))

    private fun downloader(t: FakeTransport, dir: File = folder.root) = ApkDownloader(UpdateHttp(t), dir)

    @Test
    fun completeVerifiedDownloadIsKeptWithProgress() {
        val progress = mutableListOf<Long>()
        val file = downloader(transport(FakeReply(body = apk))).download(metadata(), CancelSignal()) { done, total ->
            assertEquals(apk.size.toLong(), total)
            progress += done
        }
        assertArrayEquals(apk, file.readBytes())
        assertEquals("netvoice-12.apk", file.name)
        assertEquals(progress.sorted(), progress)
        assertEquals(apk.size.toLong(), progress.last())
        assertEquals(listOf(file.name), folder.root.list()!!.toList())
        assertEquals(sha, downloader(FakeTransport(emptyMap())).sha256Of(file))
    }

    @Test
    fun checksumMismatchDeletesTheDownload() {
        val e = failure { downloader(transport(FakeReply(body = apk))).download(metadata(checksum = "00".repeat(32)), CancelSignal()) { _, _ -> } }
        assertEquals(FailureKind.CHECKSUM_MISMATCH, e.kind)
        assertTrue(folder.root.list()!!.isEmpty())
    }

    @Test
    fun interruptedDownloadIsCleanedUp() {
        val e = failure { downloader(transport(FakeReply(body = apk, failAfter = 70_000))).download(metadata(), CancelSignal()) { _, _ -> } }
        assertEquals(FailureKind.NO_INTERNET, e.kind)
        assertTrue(folder.root.list()!!.isEmpty())
    }

    @Test
    fun truncatedOrResizedDownloadsAreRejected() {
        val short = FakeReply(body = apk.copyOf(150_000), contentLength = -1)
        assertEquals(FailureKind.SIZE_MISMATCH, failure { downloader(transport(short)).download(metadata(), CancelSignal()) { _, _ -> } }.kind)
        val declaredOther = FakeReply(body = apk, contentLength = 1)
        assertEquals(FailureKind.SIZE_MISMATCH, failure { downloader(transport(declaredOther)).download(metadata(), CancelSignal()) { _, _ -> } }.kind)
        val longer = FakeReply(body = apk + ByteArray(10), contentLength = -1)
        assertEquals(FailureKind.SIZE_MISMATCH, failure { downloader(transport(longer)).download(metadata(), CancelSignal()) { _, _ -> } }.kind)
        assertTrue(folder.root.list()!!.isEmpty())
    }

    @Test
    fun cancellationStopsAndCleansUp() {
        val signal = CancelSignal()
        val e = failure {
            downloader(transport(FakeReply(body = apk))).download(metadata(), signal) { done, _ -> if (done > 0) signal.cancel() }
        }
        assertEquals(FailureKind.CANCELLED, e.kind)
        assertTrue(folder.root.list()!!.isEmpty())
    }

    @Test
    fun leftoversFromEarlierAttemptsAreRemoved() {
        File(folder.root, "netvoice-11.apk.part").writeBytes(ByteArray(10))
        File(folder.root, "netvoice-10.apk").writeBytes(ByteArray(10))
        val file = downloader(transport(FakeReply(body = apk))).download(metadata(), CancelSignal()) { _, _ -> }
        assertEquals(listOf(file.name), folder.root.list()!!.toList())
    }

    @Test
    fun downloadRedirectedOffGithubIsBlocked() {
        val t = FakeTransport(mapOf(url to redirect("https://cdn.evil.example/netvoice.apk")))
        assertEquals(FailureKind.UNAPPROVED_SOURCE, failure { downloader(t).download(metadata(), CancelSignal()) { _, _ -> } }.kind)
        assertTrue(folder.root.list()!!.isEmpty())
    }
}

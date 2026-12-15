package com.netvoice.app.update

import android.app.Activity
import android.app.Instrumentation
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import com.netvoice.app.MainActivity
import java.io.File
import java.io.InputStream
import java.net.URL
import java.security.KeyStore
import java.security.cert.CertificateFactory
import java.util.Base64
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory

/** Runs against a fresh emulator with two disposable builds. The host confirms Android's installer UI. */
class EmulatorUpdateInstrumentation : Instrumentation() {
    private lateinit var args: Bundle

    override fun onCreate(arguments: Bundle) {
        super.onCreate(arguments)
        args = arguments
        start()
    }

    override fun onStart() {
        try {
            exerciseUpdate()
            // Self-replacement ends this process. The host verifies the installed version and saved settings.
            SystemClock.sleep(90_000)
            error("Android did not replace the app after confirmation")
        } catch (error: Exception) {
            finish(Activity.RESULT_CANCELED, Bundle().apply { putString("stream", error.stackTraceToString()) })
        }
    }

    private fun exerciseUpdate() {
        val app = targetContext
        val installed = ApkInspector.installed(app)
        check(installed.versionCode == 9L)
        val trust = TrustAnchors.parse(args.getString("metadataKey").orEmpty(), installed.signers.single())
        val certificate = Base64.getDecoder().decode(args.getString("tlsCertificate"))
        val transport = FixtureTransport(args.getString("port")!!.toInt(), certificate)
        val http = UpdateHttp(transport)
        val checker = UpdateChecker(http, trust, UpdateConfig.STABLE)

        transport.tamper = UpdateConfig.METADATA_NAME
        rejects(FailureKind.BAD_SIGNATURE) { checker.check(installed.versionCode, Build.VERSION.SDK_INT) }
        transport.tamper = null
        val (result, release) = checker.check(installed.versionCode, Build.VERSION.SDK_INT)
        check(result is CheckResult.Available && release.metadata.versionCode == 10L)
        check(checker.check(10L, Build.VERSION.SDK_INT).first is CheckResult.UpToDate)
        report("Detected versionCode 10 from signed metadata and rejected tampered metadata")

        val directory = File(app.noBackupFilesDir, "emulator-download")
        val downloader = ApkDownloader(http, directory)
        transport.tamper = UpdateConfig.APK_NAME
        rejects(FailureKind.CHECKSUM_MISMATCH) { downloader.download(release.metadata, CancelSignal()) { _, _ -> } }
        check(directory.listFiles().orEmpty().isEmpty())
        transport.tamper = null
        var downloadedBytes = 0L
        val apk = downloader.download(release.metadata, CancelSignal()) { count, _ -> downloadedBytes = count }
        check(downloadedBytes == release.metadata.apkSize)
        val identity = ApkInspector.archive(app, apk)
        ApkVerifier.verify(identity, release.metadata, installed, trust, Build.VERSION.SDK_INT)
        rejects(FailureKind.UNTRUSTED_SIGNER) {
            val untrusted = TrustAnchors(trust.metadataKeys, setOf("0".repeat(64)))
            ApkVerifier.verify(identity, release.metadata, installed, untrusted, Build.VERSION.SDK_INT)
        }
        report("Downloaded APK over TLS, rejected a tampered APK and checked the Android package signer")

        check(UpdateInstaller.canInstall(app)) { "The emulator's per-app installation permission is off" }
        check(app.getSharedPreferences("netvoice", Context.MODE_PRIVATE).edit()
            .putString("username", "Emulator Check").putString("host", "192.0.2.10").commit())
        // Keep the fixture isolated from public GitHub traffic when the activity enters the foreground.
        val updatePrefs = app.getSharedPreferences(UpdateStore.PREFERENCES, Context.MODE_PRIVATE)
        UpdateStore(PreferencesStore(updatePrefs)).autoCheck = false
        startActivitySync(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        UpdateInstaller.install(app, apk, release.metadata.apkSha256, identity.versionCode)
        report("Waiting for Android installer confirmation")
    }

    private fun rejects(kind: FailureKind, action: () -> Unit) {
        val failure = runCatching(action).exceptionOrNull()
        check(failure is UpdateException && failure.kind == kind) { "Expected $kind, got $failure" }
    }

    private fun report(message: String) = sendStatus(0, Bundle().apply { putString("stream", "$message\n") })
}

/** Maps GitHub-shaped requests to the test runner's loopback HTTPS server, after UpdateHttp checks each URL. */
private class FixtureTransport(private val port: Int, certificateBytes: ByteArray) : HttpTransport {
    private val tls = SSLContext.getInstance("TLS").apply {
        val certificate = CertificateFactory.getInstance("X.509").generateCertificate(certificateBytes.inputStream())
        val store = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
            load(null)
            setCertificateEntry("emulator", certificate)
        }
        val managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(store) }
        init(null, managers.trustManagers, null)
    }

    var tamper: String? = null

    override fun open(url: URL): HttpResponse {
        val query = if (url.path.substringAfterLast('/') == tamper) "?tampered=1" else ""
        val connection = URL("https://127.0.0.1:$port${url.path}$query").openConnection() as HttpsURLConnection
        connection.sslSocketFactory = tls.socketFactory
        connection.instanceFollowRedirects = false
        connection.connectTimeout = 10_000
        connection.readTimeout = 15_000
        return object : HttpResponse {
            override val code = connection.responseCode
            override val contentLength: Long = connection.contentLengthLong
            override val body: InputStream by lazy { connection.inputStream }
            override fun header(name: String): String? = connection.getHeaderField(name)
            override fun close() = connection.disconnect()
        }
    }
}

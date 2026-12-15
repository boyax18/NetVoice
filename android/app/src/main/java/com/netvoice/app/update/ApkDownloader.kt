package com.netvoice.app.update

import java.io.Closeable
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.URL
import java.security.MessageDigest

/** Cooperative cancellation; [cancel] also closes the active connection so a stalled read ends promptly. */
internal class CancelSignal {
    @Volatile var cancelled = false
        private set
    @Volatile private var active: Closeable? = null

    fun cancel() {
        cancelled = true
        try {
            active?.close()
        } catch (e: IOException) {
            // Closing is best effort; the read loop checks the flag.
        }
    }

    fun check() {
        if (cancelled) throw UpdateException(FailureKind.CANCELLED, "Download cancelled")
    }

    fun attach(resource: Closeable?) {
        active = resource
        if (resource != null && cancelled) cancel()
    }
}

/**
 * Downloads the release APK into app-private storage (`noBackupFilesDir/updates`). The size is enforced while
 * streaming, the SHA-256 is computed on the fly, and any partial, interrupted, cancelled or mismatching file is
 * deleted. Only a complete file with the published size and checksum is kept.
 */
internal class ApkDownloader(private val http: UpdateHttp, private val directory: File) {
    fun fileFor(metadata: VersionMetadata) = File(directory, fileName(metadata))

    fun download(metadata: VersionMetadata, cancel: CancelSignal, progress: (Long, Long) -> Unit): File {
        if (!UrlPolicy.isOfficialApkUrl(metadata.apkUrl)) {
            throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "APK location is not an approved release asset")
        }
        if (metadata.apkSize > UpdateConfig.MAX_APK_BYTES) throw UpdateException(FailureKind.TOO_LARGE, "APK too large")
        if (!directory.isDirectory && !directory.mkdirs()) throw UpdateException(FailureKind.STORAGE, "Cannot create update folder")
        clean()
        val free = directory.usableSpace
        if (free in 1 until metadata.apkSize + FREE_SPACE_MARGIN) {
            throw UpdateException(FailureKind.STORAGE, "Not enough free storage")
        }
        val partial = File(directory, "netvoice-${metadata.versionCode}.apk.part")
        val complete = fileFor(metadata)
        var kept = false
        try {
            cancel.check()
            val response = http.openFollowing(URL(metadata.apkUrl), FailureKind.MISSING_ASSET)
            cancel.attach(response)
            response.use {
                if (response.contentLength >= 0 && response.contentLength != metadata.apkSize) {
                    throw UpdateException(FailureKind.SIZE_MISMATCH, "Server size ${response.contentLength} differs from the release")
                }
                val digest = MessageDigest.getInstance("SHA-256")
                var total = 0L
                FileOutputStream(partial).use { out ->
                    val buffer = ByteArray(BUFFER)
                    progress(0, metadata.apkSize)
                    while (true) {
                        cancel.check()
                        val n = try {
                            response.body.read(buffer)
                        } catch (e: IOException) {
                            cancel.check()
                            throw UpdateHttp.classify(e)
                        }
                        if (n < 0) break
                        total += n
                        if (total > metadata.apkSize) throw UpdateException(FailureKind.SIZE_MISMATCH, "Download is larger than the release")
                        digest.update(buffer, 0, n)
                        out.write(buffer, 0, n)
                        progress(total, metadata.apkSize)
                    }
                    out.fd.sync()
                }
                if (total != metadata.apkSize) {
                    throw UpdateException(FailureKind.SIZE_MISMATCH, "Download interrupted after $total of ${metadata.apkSize} bytes")
                }
                if (digest.digest().toHex() != metadata.apkSha256) {
                    throw UpdateException(FailureKind.CHECKSUM_MISMATCH, "SHA-256 does not match the signed release")
                }
            }
            if (!partial.renameTo(complete)) throw UpdateException(FailureKind.STORAGE, "Cannot store the download")
            kept = true
            return complete
        } catch (e: IOException) {
            throw UpdateException(FailureKind.STORAGE, "Cannot write the download: ${e.javaClass.simpleName}", e)
        } finally {
            cancel.attach(null)
            if (!kept) {
                partial.delete()
                complete.delete()
            }
        }
    }

    /** Re-hashes a kept download immediately before installation. */
    fun sha256Of(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(BUFFER)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                digest.update(buffer, 0, n)
            }
        }
        return digest.digest().toHex()
    }

    /** Removes every stored update file except [keep]. */
    fun clean(keep: File? = null) {
        directory.listFiles()?.forEach { if (it != keep) it.delete() }
    }

    companion object {
        private const val BUFFER = 64 * 1024
        private const val FREE_SPACE_MARGIN = 16L * 1024 * 1024

        fun fileName(metadata: VersionMetadata) = "netvoice-${metadata.versionCode}.apk"
    }
}

internal data class ApkIdentity(
    val packageName: String,
    val versionCode: Long,
    val versionName: String?,
    /** 0 when the platform did not report it. */
    val minSdk: Int,
    /** SHA-256 of each certificate currently signing the APK contents. */
    val signers: Set<String>,
    /** SHA-256 of earlier certificates proven through an APK Signature Scheme v3 rotation lineage. */
    val lineage: Set<String>,
)

internal data class InstalledApp(val versionCode: Long, val versionName: String, val signers: Set<String>)

/** Checks a downloaded APK against the signed metadata, the trust anchors and the installed app. */
internal object ApkVerifier {
    /**
     * An installation signed outside the trust anchors (NetVoice 1.3.0 and development builds use the debug key)
     * can never accept an official update in place, so say so before anything is downloaded.
     */
    fun requireUpdatableInstall(installed: InstalledApp, trust: TrustAnchors) {
        if (installed.signers.isNotEmpty() && installed.signers.none { it in trust.apkCertificates }) {
            throw UpdateException(FailureKind.REINSTALL_REQUIRED, "Installed copy is signed with an unapproved certificate")
        }
    }

    fun verify(apk: ApkIdentity, metadata: VersionMetadata, installed: InstalledApp, trust: TrustAnchors, deviceSdk: Int) {
        if (apk.packageName != UpdateConfig.PACKAGE_NAME || apk.packageName != metadata.packageName) {
            throw UpdateException(FailureKind.WRONG_PACKAGE, "APK package is ${apk.packageName}")
        }
        if (apk.versionCode != metadata.versionCode || (apk.versionName != null && apk.versionName != metadata.versionName)) {
            throw UpdateException(FailureKind.VERSION_MISMATCH, "APK is ${apk.versionName} (${apk.versionCode})")
        }
        if (apk.versionCode <= installed.versionCode) {
            throw UpdateException(FailureKind.DOWNGRADE, "APK versionCode ${apk.versionCode} is not newer than ${installed.versionCode}")
        }
        val required = maxOf(apk.minSdk, metadata.minSdk)
        if (required > deviceSdk) throw UpdateException(FailureKind.UNSUPPORTED_ANDROID, "Requires API $required")
        if (apk.signers.size != 1) throw UpdateException(FailureKind.UNTRUSTED_SIGNER, "APK must have exactly one signer")
        val signer = apk.signers.single()
        if (signer !in trust.apkCertificates || signer != metadata.signingCertSha256) {
            throw UpdateException(FailureKind.UNTRUSTED_SIGNER, "APK signer is not the approved certificate")
        }
        // Android only accepts an update signed by the installed certificate or one that proves it through rotation.
        if (installed.signers.isNotEmpty() && installed.signers.none { it == signer || it in apk.lineage }) {
            throw UpdateException(FailureKind.REINSTALL_REQUIRED, "Installed copy is signed with a different key than the update")
        }
    }
}

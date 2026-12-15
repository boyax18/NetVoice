package com.netvoice.app.update

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.content.pm.Signature
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.provider.Settings
import com.netvoice.app.Link
import com.netvoice.app.Ptt
import com.netvoice.app.UiState
import java.io.File
import java.io.FileInputStream
import java.security.MessageDigest

/** Installation never interrupts a transmission and never disconnects a live conversation without consent. */
internal enum class InstallGate { ALLOWED, CONFIRM_DISCONNECT, WAIT_FOR_PTT }

internal fun installGate(voice: UiState): InstallGate = when {
    voice.ptt != Ptt.IDLE -> InstallGate.WAIT_FOR_PTT
    voice.link != Link.DISCONNECTED -> InstallGate.CONFIRM_DISCONNECT
    else -> InstallGate.ALLOWED
}

internal sealed interface InstallOutcome {
    data object Succeeded : InstallOutcome
    data object Cancelled : InstallOutcome
    data class Failed(val reason: String) : InstallOutcome
}

/** Maps a PackageInstaller session status to a user-facing outcome. */
internal fun installOutcome(status: Int, message: String?): InstallOutcome = when (status) {
    PackageInstaller.STATUS_SUCCESS -> InstallOutcome.Succeeded
    PackageInstaller.STATUS_FAILURE_ABORTED -> InstallOutcome.Cancelled
    PackageInstaller.STATUS_FAILURE_BLOCKED -> InstallOutcome.Failed("Installation was blocked by this device's policy.")
    PackageInstaller.STATUS_FAILURE_CONFLICT -> InstallOutcome.Failed(
        "The update conflicts with the installed app, usually because it was signed with a different key. " +
            "Uninstall NetVoice and install it from the official website.",
    )
    PackageInstaller.STATUS_FAILURE_INCOMPATIBLE -> InstallOutcome.Failed("The update is not compatible with this phone.")
    PackageInstaller.STATUS_FAILURE_INVALID -> InstallOutcome.Failed("Android reported the update file as invalid.")
    PackageInstaller.STATUS_FAILURE_STORAGE -> InstallOutcome.Failed("There is not enough storage to install the update.")
    else -> InstallOutcome.Failed("Android could not install the update" + (message?.let { " ($it)." } ?: "."))
}

/** Reads package identity and signing certificates with the platform's own (signature-verifying) APK parser. */
internal object ApkInspector {
    @Suppress("DEPRECATION")
    fun archive(context: Context, file: File): ApkIdentity {
        val pm = context.packageManager
        val flags = if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES
        val info = (
            if (Build.VERSION.SDK_INT >= 33) {
                pm.getPackageArchiveInfo(file.path, PackageManager.PackageInfoFlags.of(flags.toLong()))
            } else {
                pm.getPackageArchiveInfo(file.path, flags)
            }
            ) ?: throw UpdateException(FailureKind.INVALID_APK, "The platform could not parse the APK")
        val (signers, lineage) = certificates(info)
        if (signers.isEmpty()) throw UpdateException(FailureKind.INVALID_APK, "The APK has no valid signature")
        return ApkIdentity(info.packageName, versionCode(info), info.versionName, info.applicationInfo?.minSdkVersion ?: 0, signers, lineage)
    }

    @Suppress("DEPRECATION")
    fun installed(context: Context): InstalledApp {
        val pm = context.packageManager
        val flags = if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES
        val info = if (Build.VERSION.SDK_INT >= 33) {
            pm.getPackageInfo(context.packageName, PackageManager.PackageInfoFlags.of(flags.toLong()))
        } else {
            pm.getPackageInfo(context.packageName, flags)
        }
        return InstalledApp(versionCode(info), info.versionName ?: "", certificates(info).first)
    }

    @Suppress("DEPRECATION")
    private fun versionCode(info: PackageInfo): Long =
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()

    @Suppress("DEPRECATION")
    private fun certificates(info: PackageInfo): Pair<Set<String>, Set<String>> {
        if (Build.VERSION.SDK_INT >= 28) {
            val signing = info.signingInfo ?: return emptySet<String>() to emptySet()
            val current = signing.apkContentsSigners.orEmpty().map(::fingerprint).toSet()
            val history = if (signing.hasMultipleSigners()) emptyList() else signing.signingCertificateHistory.orEmpty().map(::fingerprint)
            return current to (history.toSet() - current)
        }
        return info.signatures.orEmpty().map(::fingerprint).toSet() to emptySet()
    }

    private fun fingerprint(signature: Signature): String = sha256(signature.toByteArray()).toHex()
}

/** Chooses a validated internet network, so a LAN-only Wi-Fi does not block checks when mobile data works. */
internal object UpdateNetwork {
    @Suppress("DEPRECATION") // allNetworks: still the only synchronous way to enumerate candidate networks.
    fun choose(context: Context, preferred: Network?): Network? {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return preferred
        fun usable(network: Network?): Boolean {
            val caps = network?.let(cm::getNetworkCapabilities) ?: return false
            return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        }
        if (usable(preferred)) return preferred
        if (usable(cm.activeNetwork)) return cm.activeNetwork
        return cm.allNetworks.firstOrNull(::usable) ?: preferred
    }
}

/** Installs a verified APK through Android's PackageInstaller; Android asks the user to approve it. */
internal object UpdateInstaller {
    const val ACTION_STATUS = "com.netvoice.app.UPDATE_INSTALL_STATUS"
    const val EXTRA_VERSION_CODE = "version_code"

    fun canInstall(context: Context): Boolean = context.packageManager.canRequestPackageInstalls()

    fun permissionIntent(context: Context): Intent =
        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))

    /** Abandons stale sessions, streams the APK into a new session (re-hashing it) and commits. */
    fun install(context: Context, apk: File, expectedSha256: String, versionCode: Long) {
        val installer = context.packageManager.packageInstaller
        installer.mySessions.forEach { stale ->
            try {
                installer.abandonSession(stale.sessionId)
            } catch (e: SecurityException) {
                // Already finished.
            }
        }
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            setSize(apk.length())
            setInstallReason(PackageManager.INSTALL_REASON_USER)
            // Never install silently: even when NetVoice is its own installer of record, Android must ask the user.
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED)
        }
        val sessionId = installer.createSession(params)
        var committed = false
        try {
            installer.openSession(sessionId).use { session ->
                val digest = MessageDigest.getInstance("SHA-256")
                FileInputStream(apk).use { input ->
                    session.openWrite(UpdateConfig.APK_NAME, 0, apk.length()).use { out ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            val n = input.read(buffer)
                            if (n < 0) break
                            digest.update(buffer, 0, n)
                            out.write(buffer, 0, n)
                        }
                        session.fsync(out)
                    }
                }
                if (digest.digest().toHex() != expectedSha256) {
                    throw UpdateException(FailureKind.CHECKSUM_MISMATCH, "APK changed before installation")
                }
                val status = Intent(context, InstallResultReceiver::class.java)
                    .setAction(ACTION_STATUS)
                    .putExtra(EXTRA_VERSION_CODE, versionCode)
                // PackageInstaller fills in the status extras, so this PendingIntent must be mutable.
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
                session.commit(PendingIntent.getBroadcast(context, sessionId, status, flags).intentSender)
                committed = true
            }
        } finally {
            if (!committed) {
                try {
                    installer.abandonSession(sessionId)
                } catch (e: SecurityException) {
                    // Session already gone.
                }
            }
        }
    }
}

/** Session results from PackageInstaller. Not exported: only the system's callback via our PendingIntent arrives. */
class InstallResultReceiver : BroadcastReceiver() {
    @SuppressLint("UnsafeIntentLaunch") // The confirmation intent comes from PackageInstaller to a non-exported receiver.
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != UpdateInstaller.ACTION_STATUS) return
        val manager = UpdateManager.get(context)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            val confirm = if (Build.VERSION.SDK_INT >= 33) {
                intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_INTENT)
            }
            manager.onInstallNeedsConfirmation(confirm)
        } else {
            manager.onInstallFinished(installOutcome(status, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)))
        }
    }
}

/** Runs in the updated app after an in-place update: records the result and restores the schedule. */
class PackageReplacedReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) UpdateManager.get(context).onPackageReplaced()
    }
}

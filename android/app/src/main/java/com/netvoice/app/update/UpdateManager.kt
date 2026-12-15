package com.netvoice.app.update

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import java.io.File
import java.io.IOException
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

internal enum class UpdatePhase {
    IDLE, CHECKING, UP_TO_DATE, AVAILABLE, DOWNLOADING, VERIFYING, READY_TO_INSTALL, PERMISSION_REQUIRED,
    INSTALLING, INSTALLED, INSTALL_FAILED, OFFLINE, VERIFICATION_FAILED, UNSUPPORTED, FAILED,
}

/** Phases during which a check must not replace the current flow. */
private val FLOW_PHASES = setOf(
    UpdatePhase.DOWNLOADING, UpdatePhase.VERIFYING, UpdatePhase.READY_TO_INSTALL,
    UpdatePhase.PERMISSION_REQUIRED, UpdatePhase.INSTALLING,
)

internal data class UpdateUiState(
    val phase: UpdatePhase = UpdatePhase.IDLE,
    val installedName: String = "",
    val installedCode: Long = 0,
    val latest: VersionMetadata? = null,
    val lastSuccessfulCheck: Long = 0,
    val autoCheck: Boolean = true,
    val downloaded: Long = 0,
    val total: Long = 0,
    val failure: FailureKind? = null,
    val detail: String? = null,
    val message: String? = null,
    val notificationsAllowed: Boolean = true,
    val snoozed: Boolean = false,
    val confirmationPending: Boolean = false,
    val autoInstall: Boolean = false,
    val configured: Boolean = true,
    val channel: String = UpdateConfig.STABLE,
) {
    val updateAvailable: Boolean get() = latest != null && latest.versionCode > installedCode
    val inFlow: Boolean get() = phase in FLOW_PHASES
}

private class CheckRun(val result: CheckResult?, val error: UpdateException?)

/** Pure state transitions, kept separate from Android so they can be unit tested. */
internal object UpdateStates {
    fun withResult(state: UpdateUiState, result: CheckResult, snoozed: Boolean): UpdateUiState = when (result) {
        is CheckResult.UpToDate -> state.copy(phase = UpdatePhase.UP_TO_DATE, latest = result.latest, failure = null, snoozed = false)
        is CheckResult.Available -> state.copy(phase = UpdatePhase.AVAILABLE, latest = result.latest, failure = null, snoozed = snoozed)
        is CheckResult.Unsupported -> state.copy(
            phase = UpdatePhase.UNSUPPORTED, latest = result.latest, failure = FailureKind.UNSUPPORTED_ANDROID, snoozed = snoozed,
        )
    }

    fun failed(state: UpdateUiState, e: UpdateException): UpdateUiState {
        val phase = when (e.kind.group) {
            FailureGroup.OFFLINE -> UpdatePhase.OFFLINE
            FailureGroup.VERIFICATION -> UpdatePhase.VERIFICATION_FAILED
            FailureGroup.UNSUPPORTED -> UpdatePhase.UNSUPPORTED
            FailureGroup.PERMISSION -> UpdatePhase.PERMISSION_REQUIRED
            FailureGroup.INSTALL -> UpdatePhase.INSTALL_FAILED
            FailureGroup.SOURCE, FailureGroup.LOCAL ->
                if (e.kind == FailureKind.CANCELLED && state.updateAvailable) UpdatePhase.AVAILABLE else UpdatePhase.FAILED
        }
        val message = if (e.kind == FailureKind.CANCELLED) FailureKind.CANCELLED.userMessage else null
        return state.copy(
            phase = phase, failure = e.kind.takeIf { it != FailureKind.CANCELLED }, detail = e.message,
            message = message, downloaded = 0,
        )
    }

    /** "Update Now" proceeds to installation only once a verified file is ready, never while it is still downloading. */
    fun shouldAutoInstall(state: UpdateUiState): Boolean = state.autoInstall && state.phase == UpdatePhase.READY_TO_INSTALL
}

/**
 * Process-wide application-update controller, independent of [com.netvoice.app.NetVoiceClient]: it needs no
 * server connection, username, server address, voice session or Background Listening, and its failures never
 * touch the LAN connection. Network and file work runs on its own threads; listeners run on the main thread.
 */
class UpdateManager private constructor(context: Context) {
    internal fun interface Listener {
        fun onUpdateState(state: UpdateUiState)
    }

    private val app = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private val executor = Executors.newSingleThreadExecutor { Thread(it, "nv-updates").apply { isDaemon = true } }
    private val checks = SingleFlight<CheckRun>(
        Executors.newSingleThreadExecutor { Thread(it, "nv-update-check").apply { isDaemon = true } },
    )
    private val store = UpdateStore(PreferencesStore(app.getSharedPreferences(UpdateStore.PREFERENCES, Context.MODE_PRIVATE)))
    private val trust = TrustAnchors.compiled
    private val channel = UpdateConfig.channel
    private val directory = File(app.noBackupFilesDir, "updates")
    private val listeners = mutableListOf<Listener>()

    @Volatile private var state: UpdateUiState
    @Volatile private var cancel: CancelSignal? = null
    @Volatile private var readyFile: File? = null
    private var confirmation: Intent? = null

    init {
        val installed = installedApp()
        val cached = store.loadRelease(trust, channel)?.metadata
        state = UpdateUiState(
            installedName = installed.versionName,
            installedCode = installed.versionCode,
            latest = cached,
            lastSuccessfulCheck = store.lastSuccessfulCheck,
            autoCheck = store.autoCheck,
            notificationsAllowed = UpdateNotifier.permitted(app),
            configured = trust.configured,
            channel = channel,
        ).let { initial ->
            if (cached == null) initial else initial.withResult(CheckUpdate.classify(cached, installed.versionCode))
        }
        // A download never survives the process; remove leftovers (including after a completed update).
        executor.execute { ApkDownloader(UpdateHttp(UrlConnectionTransport(null)), directory).clean() }
        reconcileInstalledVersion(installed)
    }

    internal val current: UpdateUiState get() = state

    // ------------------------------------------------------------------ listeners (main thread)
    internal fun addListener(listener: Listener) {
        listeners += listener
        listener.onUpdateState(state)
    }

    internal fun removeListener(listener: Listener) {
        listeners -= listener
    }

    private fun publish(transform: UpdateUiState.() -> UpdateUiState) {
        synchronized(this) { state = state.transform() }
        // Deliver the newest state when the main thread runs, so late posts can never show a stale snapshot.
        main.post {
            val snapshot = state
            listeners.toList().forEach { it.onUpdateState(snapshot) }
        }
    }

    // ------------------------------------------------------------------ triggers
    /** App opened: keep the periodic schedule and run a throttled automatic check. */
    fun onAppStarted() {
        schedule()
        refreshPermissionState()
        checkAutomatically()
    }

    fun onConnectionScreen() = checkAutomatically()

    fun checkNow() = startCheck()

    private fun checkAutomatically() {
        val now = System.currentTimeMillis()
        if (!store.automaticCheckAllowed(now) || !trust.configured) return
        if (now - store.lastAttempt < FOREGROUND_THROTTLE_MS) return
        startCheck()
    }

    private fun startCheck() {
        if (state.inFlow || checks.running) return
        if (!trust.configured) {
            publish { copy(phase = UpdatePhase.FAILED, failure = FailureKind.NOT_CONFIGURED, detail = null, message = null) }
            return
        }
        publish { copy(phase = UpdatePhase.CHECKING, failure = null, detail = null, message = null) }
        checks.run { performCheck(null) }
    }

    /** WorkManager entry point (worker thread). Returns true when a retry with backoff is worthwhile. */
    internal fun runBackgroundCheck(network: Network?): Boolean {
        if (!store.automaticCheckAllowed(System.currentTimeMillis()) || !trust.configured || state.inFlow) return false
        val run = try {
            checks.run { performCheck(network) }.get(CHECK_TIMEOUT_SECONDS, TimeUnit.SECONDS)
        } catch (e: Exception) {
            Log.w(TAG, "Background update check did not finish", e)
            return true
        }
        val result = run.result
        if (result is CheckResult.Available) {
            val now = System.currentTimeMillis()
            if (NotificationPolicy.shouldNotify(result.latest.versionCode, installedApp().versionCode, store, now) &&
                UpdateNotifier.show(app, result.latest)
            ) {
                store.notifiedVersionCode = result.latest.versionCode
            }
        }
        return run.error?.kind?.retryable == true
    }

    private fun performCheck(network: Network?): CheckRun {
        store.lastAttempt = System.currentTimeMillis()
        val installed = installedApp()
        return try {
            val transport = UrlConnectionTransport(UpdateNetwork.choose(app, network))
            val (result, release) = UpdateChecker(UpdateHttp(transport), trust, channel)
                .check(installed.versionCode, Build.VERSION.SDK_INT)
            store.saveRelease(release)
            store.lastSuccessfulCheck = System.currentTimeMillis()
            store.retryNotBefore = 0
            publish {
                val updated = copy(installedName = installed.versionName, installedCode = installed.versionCode,
                    lastSuccessfulCheck = store.lastSuccessfulCheck)
                if (inFlow) updated else updated.withResult(result)
            }
            CheckRun(result, null)
        } catch (e: UpdateException) {
            Log.i(TAG, "Update check failed: ${e.kind} ${e.message}")
            if (e.kind == FailureKind.RATE_LIMITED) store.rateLimited(e.retryAfterSeconds, System.currentTimeMillis())
            publish { if (inFlow) this else failed(e) }
            CheckRun(null, e)
        } catch (e: RuntimeException) {
            Log.w(TAG, "Update check failed unexpectedly", e)
            val failure = UpdateException(FailureKind.HTTP_ERROR, e.javaClass.simpleName, e)
            publish { if (inFlow) this else failed(failure) }
            CheckRun(null, failure)
        }
    }

    // ------------------------------------------------------------------ download and verification
    /** "Update Now": download, verify, then (if [installAfter]) let the visible activity start installation. */
    fun startUpdate(installAfter: Boolean) {
        val snapshot = state
        val metadata = snapshot.latest
        if (metadata == null || !snapshot.updateAvailable) {
            checkNow()
            return
        }
        when (snapshot.phase) {
            UpdatePhase.DOWNLOADING, UpdatePhase.VERIFYING, UpdatePhase.INSTALLING -> return
            UpdatePhase.READY_TO_INSTALL, UpdatePhase.PERMISSION_REQUIRED, UpdatePhase.INSTALL_FAILED ->
                // A verified download for this exact version is still on disk: offer installation again.
                if (readyFile?.isFile == true && readyFile?.name == ApkDownloader.fileName(metadata)) {
                    publish {
                        copy(phase = UpdatePhase.READY_TO_INSTALL, failure = null, detail = null, autoInstall = installAfter)
                    }
                    return
                }
            else -> Unit
        }
        if (metadata.minSdk > Build.VERSION.SDK_INT) {
            publish { failed(UpdateException(FailureKind.UNSUPPORTED_ANDROID, "Requires API ${metadata.minSdk}")) }
            return
        }
        // Fail before downloading when Android could never accept the update over this installation.
        try {
            ApkVerifier.requireUpdatableInstall(installedApp(), trust)
        } catch (e: UpdateException) {
            publish { failed(e) }
            return
        }
        val signal = CancelSignal()
        cancel = signal
        publish {
            copy(phase = UpdatePhase.DOWNLOADING, downloaded = 0, total = metadata.apkSize, failure = null, detail = null,
                message = null, autoInstall = installAfter)
        }
        executor.execute {
            val downloader = ApkDownloader(UpdateHttp(UrlConnectionTransport(UpdateNetwork.choose(app, null))), directory)
            try {
                var lastPublish = 0L
                val file = downloader.download(metadata, signal) { done, total ->
                    val now = SystemClock.elapsedRealtime()
                    if (done == total || now - lastPublish >= PROGRESS_INTERVAL_MS) {
                        lastPublish = now
                        publish { copy(downloaded = done, total = total) }
                    }
                }
                publish { copy(phase = UpdatePhase.VERIFYING) }
                verifyApk(file, metadata)
                readyFile = file
                publish { copy(phase = UpdatePhase.READY_TO_INSTALL, downloaded = metadata.apkSize, message = null) }
            } catch (e: UpdateException) {
                downloader.clean()
                readyFile = null
                Log.i(TAG, "Update download failed: ${e.kind} ${e.message}")
                publish { failed(e).copy(autoInstall = false) }
            } catch (e: RuntimeException) {
                downloader.clean()
                readyFile = null
                Log.w(TAG, "Update download failed unexpectedly", e)
                publish { failed(UpdateException(FailureKind.INVALID_APK, e.javaClass.simpleName, e)).copy(autoInstall = false) }
            } finally {
                if (cancel === signal) cancel = null
            }
        }
    }

    fun cancelDownload() {
        cancel?.cancel()
    }

    private fun verifyApk(file: File, metadata: VersionMetadata) {
        val identity = ApkInspector.archive(app, file)
        ApkVerifier.verify(identity, metadata, installedApp(), trust, Build.VERSION.SDK_INT)
    }

    // ------------------------------------------------------------------ installation (main thread)
    /** True once per "Update Now" when its verified download is ready; the flag survives the download itself. */
    internal fun consumeAutoInstall(): Boolean {
        synchronized(this) {
            if (!UpdateStates.shouldAutoInstall(state)) return false
            state = state.copy(autoInstall = false)
        }
        publish { this }
        return true
    }

    /** Called by the activity once the voice-session gate allows it. Android still asks the user to approve. */
    fun install() {
        val snapshot = state
        // Duplicate taps, or a tap while a download is still being written or verified, never start a second session.
        if (snapshot.phase == UpdatePhase.INSTALLING || snapshot.phase == UpdatePhase.DOWNLOADING ||
            snapshot.phase == UpdatePhase.VERIFYING
        ) {
            return
        }
        val metadata = snapshot.latest ?: return
        val file = readyFile
        if (file == null || !file.isFile || file.name != ApkDownloader.fileName(metadata)) {
            publish { copy(phase = UpdatePhase.AVAILABLE, message = "Download the update again before installing.") }
            return
        }
        if (!UpdateInstaller.canInstall(app)) {
            publish {
                copy(phase = UpdatePhase.PERMISSION_REQUIRED, failure = FailureKind.PERMISSION_DENIED, detail = null, message = null)
            }
            return
        }
        publish { copy(phase = UpdatePhase.INSTALLING, failure = null, detail = null, message = null, autoInstall = false) }
        store.pendingInstallVersionCode = metadata.versionCode
        executor.execute {
            try {
                verifyApk(file, metadata)
                UpdateInstaller.install(app, file, metadata.apkSha256, metadata.versionCode)
            } catch (e: UpdateException) {
                store.pendingInstallVersionCode = 0
                if (e.kind.group == FailureGroup.VERIFICATION) {
                    readyFile = null
                    file.delete()
                }
                publish { failed(e) }
            } catch (e: IOException) {
                installFailed("Could not pass the update to Android (${e.javaClass.simpleName}).")
            } catch (e: RuntimeException) {
                installFailed("Could not pass the update to Android (${e.javaClass.simpleName}).")
            }
        }
    }

    private fun installFailed(reason: String) {
        store.pendingInstallVersionCode = 0
        publish { copy(phase = UpdatePhase.INSTALL_FAILED, failure = FailureKind.INSTALL_FAILED, detail = reason) }
    }

    internal fun onInstallNeedsConfirmation(intent: Intent?) {
        if (intent == null) {
            onInstallFinished(InstallOutcome.Failed("Android did not provide the installation confirmation screen."))
            return
        }
        main.post {
            confirmation = intent
            publish { copy(confirmationPending = true) }
        }
    }

    /** The system confirmation screen, launched by the visible activity. */
    internal fun takeConfirmation(): Intent? {
        val intent = confirmation ?: return null
        confirmation = null
        publish { copy(confirmationPending = false) }
        return intent
    }

    internal fun onInstallFinished(outcome: InstallOutcome) {
        when (outcome) {
            InstallOutcome.Succeeded -> reconcileInstalledVersion(installedApp())
            InstallOutcome.Cancelled -> {
                store.pendingInstallVersionCode = 0
                publish {
                    copy(phase = UpdatePhase.READY_TO_INSTALL, confirmationPending = false,
                        message = "Installation cancelled. Tap Install update when you are ready.")
                }
            }
            is InstallOutcome.Failed -> {
                store.pendingInstallVersionCode = 0
                publish {
                    copy(phase = UpdatePhase.INSTALL_FAILED, failure = FailureKind.INSTALL_FAILED, detail = outcome.reason,
                        confirmationPending = false)
                }
            }
        }
    }

    /** Back from Android settings. Returns true when install permission was just granted for a waiting update. */
    fun onResumed(): Boolean {
        refreshPermissionState()
        if (state.phase == UpdatePhase.PERMISSION_REQUIRED && UpdateInstaller.canInstall(app) && readyFile?.isFile == true) {
            publish { copy(phase = UpdatePhase.READY_TO_INSTALL, failure = null, message = "Permission granted.") }
            return true
        }
        return false
    }

    internal fun onPackageReplaced() {
        UpdateNotifier.cancel(app)
        schedule()
        reconcileInstalledVersion(installedApp())
    }

    /** Confirms the installed version after an update and reports an update that did not complete. */
    private fun reconcileInstalledVersion(installed: InstalledApp) {
        val previous = store.lastKnownVersionCode
        val pending = store.pendingInstallVersionCode
        store.lastKnownVersionCode = installed.versionCode
        store.pendingInstallVersionCode = 0
        when {
            previous in 1 until installed.versionCode -> {
                UpdateNotifier.cancel(app)
                publish {
                    copy(installedName = installed.versionName, installedCode = installed.versionCode,
                        phase = UpdatePhase.INSTALLED, message = "NetVoice was updated to ${installed.versionName}.")
                }
            }
            pending > installed.versionCode -> publish {
                copy(message = "The last update was not installed. You can try again from Application Updates.")
            }
        }
    }

    // ------------------------------------------------------------------ preferences
    fun remindLater(versionCode: Long? = state.latest?.versionCode) {
        val code = versionCode ?: return
        store.remindLater(code, System.currentTimeMillis())
        UpdateNotifier.cancel(app)
        publish { copy(snoozed = true, message = "We'll remind you about this version tomorrow.") }
    }

    fun setAutoCheck(enabled: Boolean) {
        store.autoCheck = enabled
        schedule()
        if (!enabled) UpdateNotifier.cancel(app)
        publish { copy(autoCheck = enabled) }
    }

    fun refreshPermissionState() {
        val allowed = UpdateNotifier.permitted(app)
        if (allowed != state.notificationsAllowed) publish { copy(notificationsAllowed = allowed) }
    }

    /** Whether NetVoice has already shown Android's notification permission request for updates. */
    internal val notificationPermissionAsked: Boolean get() = store.notificationPermissionAsked

    internal fun noteNotificationPermissionRequested() {
        store.notificationPermissionAsked = true
    }

    /** True once: whether the app should ask for notification permission on behalf of update notifications. */
    internal fun shouldAskNotificationPermission(): Boolean {
        if (Build.VERSION.SDK_INT < 33 || !store.autoCheck || store.notificationPermissionAsked || state.notificationsAllowed) {
            return false
        }
        store.notificationPermissionAsked = true
        return true
    }

    fun clearMessage() {
        if (state.message != null) publish { copy(message = null) }
    }

    private fun schedule() {
        try {
            UpdateScheduler.apply(WorkManagerPeriodicWork(app), store.autoCheck && trust.configured)
        } catch (e: IllegalStateException) {
            Log.w(TAG, "WorkManager is unavailable", e)
        }
    }

    private fun installedApp(): InstalledApp = ApkInspector.installed(app)

    private fun UpdateUiState.withResult(result: CheckResult): UpdateUiState =
        UpdateStates.withResult(this, result, store.isSnoozed(result.latest.versionCode, System.currentTimeMillis()))

    private fun UpdateUiState.failed(e: UpdateException): UpdateUiState = UpdateStates.failed(this, e)

    companion object {
        private const val TAG = "NetVoiceUpdates"
        private const val FOREGROUND_THROTTLE_MS = 5 * 60 * 1000L
        private const val CHECK_TIMEOUT_SECONDS = 120L
        private const val PROGRESS_INTERVAL_MS = 250L

        @SuppressLint("StaticFieldLeak") // Holds the application context only.
        @Volatile private var instance: UpdateManager? = null

        fun get(context: Context): UpdateManager =
            instance ?: synchronized(this) {
                instance ?: UpdateManager(context.applicationContext).also { instance = it }
            }
    }
}

/** Classification shared by the manager's cached state and the checker. */
internal object CheckUpdate {
    fun classify(latest: VersionMetadata, installedVersionCode: Long): CheckResult =
        UpdateChecker.classify(latest, installedVersionCode, Build.VERSION.SDK_INT)
}

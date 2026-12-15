package com.netvoice.app.update

import android.content.pm.PackageInstaller
import androidx.work.BackoffPolicy
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequest
import com.netvoice.app.Link
import com.netvoice.app.NetVoiceService
import com.netvoice.app.Ptt
import com.netvoice.app.SessionInfo
import com.netvoice.app.UiState
import com.netvoice.app.ui.updateSummary
import com.netvoice.app.update.UpdateFixtures.DEBUG_CERT
import com.netvoice.app.update.UpdateFixtures.OTHER_CERT
import com.netvoice.app.update.UpdateFixtures.PRODUCTION_CERT
import com.netvoice.app.update.UpdateFixtures.metadataJson
import com.netvoice.app.update.UpdateFixtures.parse
import com.netvoice.app.update.UpdateFixtures.sign
import com.netvoice.app.update.UpdateFixtures.trust
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class ApkVerifierTest {
    private val metadata = parse(metadataJson(versionCode = 12, versionName = "1.4.1", minSdk = 26))
    private val installed = InstalledApp(11, "1.4.0", setOf(PRODUCTION_CERT))
    private val good = ApkIdentity("com.netvoice.app", 12, "1.4.1", 26, setOf(PRODUCTION_CERT), emptySet())

    private fun kind(apk: ApkIdentity = good, app: InstalledApp = installed, sdk: Int = 37) =
        assertThrows(UpdateException::class.java) { ApkVerifier.verify(apk, metadata, app, trust(), sdk) }.kind

    @Test
    fun officialUpdateIsAccepted() {
        ApkVerifier.verify(good, metadata, installed, trust(), 37)
    }

    @Test
    fun wrongPackageNameIsRejected() {
        assertEquals(FailureKind.WRONG_PACKAGE, kind(good.copy(packageName = "com.netvoice.app.evil")))
    }

    @Test
    fun apkMustMatchTheSignedVersion() {
        assertEquals(FailureKind.VERSION_MISMATCH, kind(good.copy(versionCode = 13)))
        assertEquals(FailureKind.VERSION_MISMATCH, kind(good.copy(versionName = "9.9.9")))
    }

    @Test
    fun downgradeOrReinstallOfTheSameVersionIsRejected() {
        assertEquals(FailureKind.DOWNGRADE, kind(app = installed.copy(versionCode = 12)))
        assertEquals(FailureKind.DOWNGRADE, kind(app = installed.copy(versionCode = 20)))
    }

    @Test
    fun androidCompatibilityIsEnforced() {
        assertEquals(FailureKind.UNSUPPORTED_ANDROID, kind(good.copy(minSdk = 38)))
        assertEquals(FailureKind.UNSUPPORTED_ANDROID, kind(sdk = 25))
    }

    @Test
    fun unauthorizedSigningIdentitiesAreRejected() {
        assertEquals(FailureKind.UNTRUSTED_SIGNER, kind(good.copy(signers = setOf(OTHER_CERT))))
        assertEquals(FailureKind.UNTRUSTED_SIGNER, kind(good.copy(signers = setOf(DEBUG_CERT))))
        assertEquals(FailureKind.UNTRUSTED_SIGNER, kind(good.copy(signers = setOf(PRODUCTION_CERT, OTHER_CERT))))
        assertEquals(FailureKind.UNTRUSTED_SIGNER, kind(good.copy(signers = emptySet())))
    }

    @Test
    fun debugSigned130InstallNeedsAOneTimeReinstall() {
        val legacy = InstalledApp(8, "1.3.0", setOf(DEBUG_CERT))
        assertEquals(FailureKind.REINSTALL_REQUIRED, kind(app = legacy))
        val e = assertThrows(UpdateException::class.java) { ApkVerifier.requireUpdatableInstall(legacy, trust()) }
        assertEquals(FailureKind.REINSTALL_REQUIRED, e.kind)
        ApkVerifier.requireUpdatableInstall(installed, trust())
    }

    @Test
    fun rotatedKeyWithProvenLineageIsAccepted() {
        val rotatedTrust = trust(certificates = "$PRODUCTION_CERT;$OTHER_CERT")
        val rotatedMetadata = parse(metadataJson(cert = OTHER_CERT), trust = rotatedTrust)
        val rotated = good.copy(signers = setOf(OTHER_CERT), lineage = setOf(PRODUCTION_CERT))
        ApkVerifier.verify(rotated, rotatedMetadata, installed, rotatedTrust, 37)
        val unproven = rotated.copy(lineage = emptySet())
        assertEquals(
            FailureKind.REINSTALL_REQUIRED,
            assertThrows(UpdateException::class.java) { ApkVerifier.verify(unproven, rotatedMetadata, installed, rotatedTrust, 37) }.kind,
        )
    }
}

class UpdateNotificationPolicyTest {
    private val day = UpdateStore.REMIND_DELAY_MS

    @Test
    fun eachVersionIsNotifiedOnce() {
        val store = UpdateStore(MemoryStore())
        assertTrue(NotificationPolicy.shouldNotify(12, 11, store, 0))
        store.notifiedVersionCode = 12
        assertFalse(NotificationPolicy.shouldNotify(12, 11, store, 1000))
        assertTrue(NotificationPolicy.shouldNotify(13, 11, store, 1000))
    }

    @Test
    fun noNotificationForInstalledOrOlderVersionsOrWhenTurnedOff() {
        val store = UpdateStore(MemoryStore())
        assertFalse(NotificationPolicy.shouldNotify(11, 11, store, 0))
        assertFalse(NotificationPolicy.shouldNotify(10, 11, store, 0))
        store.autoCheck = false
        assertFalse(NotificationPolicy.shouldNotify(12, 11, store, 0))
    }

    @Test
    fun remindMeLaterSilencesThatVersionForADay() {
        val store = UpdateStore(MemoryStore())
        store.notifiedVersionCode = 12
        store.remindLater(12, now = 0)
        assertFalse(NotificationPolicy.shouldNotify(12, 11, store, day - 1))
        assertTrue(NotificationPolicy.shouldNotify(12, 11, store, day))
        assertTrue("a newer version is not snoozed", NotificationPolicy.shouldNotify(13, 11, store, 10))
    }

    @Test
    fun rateLimitsDelayAutomaticChecksWithinBounds() {
        val store = UpdateStore(MemoryStore())
        assertTrue(store.automaticCheckAllowed(0))
        store.rateLimited(retryAfterSeconds = 30, now = 0)
        assertEquals(UpdateStore.MIN_RATE_LIMIT_DELAY_MS, store.retryNotBefore)
        store.rateLimited(retryAfterSeconds = 3600, now = 0)
        assertEquals(3_600_000L, store.retryNotBefore)
        store.rateLimited(retryAfterSeconds = 10_000_000, now = 0)
        assertEquals(UpdateStore.MAX_RATE_LIMIT_DELAY_MS, store.retryNotBefore)
        assertFalse(store.automaticCheckAllowed(UpdateStore.MAX_RATE_LIMIT_DELAY_MS - 1))
        assertTrue(store.automaticCheckAllowed(UpdateStore.MAX_RATE_LIMIT_DELAY_MS))
        store.autoCheck = false
        assertFalse(store.automaticCheckAllowed(Long.MAX_VALUE))
    }

    @Test
    fun cachedReleaseIsReverifiedAndDroppedWhenTampered() {
        val kv = MemoryStore()
        val store = UpdateStore(kv)
        val metadata = metadataJson()
        store.saveRelease(UpdateChecker.verify(metadata, sign(metadata), trust(), UpdateConfig.STABLE))
        assertEquals(12L, store.loadRelease(trust(), UpdateConfig.STABLE)?.metadata?.versionCode)
        // A different trust set (for example after a key change) no longer accepts the cache.
        assertNull(store.loadRelease(trust(UpdateFixtures.strangerKey), UpdateConfig.STABLE))
        assertNull(kv.getString("latest_metadata"))

        store.saveRelease(UpdateChecker.verify(metadata, sign(metadata), trust(), UpdateConfig.STABLE))
        val tampered = String(metadata).replace("Fixes", "Evil!").toByteArray()
        kv.putString("latest_metadata", java.util.Base64.getEncoder().encodeToString(tampered))
        assertNull(store.loadRelease(trust(), UpdateConfig.STABLE))
        kv.putString("latest_metadata", "%%%not base64")
        kv.putString("latest_signature", "x")
        assertNull(store.loadRelease(trust(), UpdateConfig.STABLE))
    }
}

class UpdateConcurrencyTest {
    @Test
    fun concurrentChecksShareOneRequest() {
        val executor = Executors.newFixedThreadPool(4)
        val single = SingleFlight<Int>(executor)
        val started = AtomicInteger()
        val release = CountDownLatch(1)
        val first = single.run { started.incrementAndGet(); release.await(5, TimeUnit.SECONDS); 42 }
        val callers = (1..8).map { single.run { started.incrementAndGet(); -1 } }
        assertTrue(single.running)
        callers.forEach { assertSame(first, it) }
        release.countDown()
        assertEquals(42, first.get(5, TimeUnit.SECONDS))
        assertEquals(1, started.get())
        assertFalse(single.running)
        assertEquals(7, single.run { 7 }.get(5, TimeUnit.SECONDS)) // a later check runs again
        executor.shutdownNow()
    }
}

class UpdateSchedulerTest {
    private class RecordingWork : PeriodicWork {
        val enqueued = mutableListOf<Triple<String, ExistingPeriodicWorkPolicy, PeriodicWorkRequest>>()
        val cancelled = mutableListOf<String>()
        override fun enqueue(name: String, policy: ExistingPeriodicWorkPolicy, request: PeriodicWorkRequest) {
            enqueued += Triple(name, policy, request)
        }
        override fun cancel(name: String) {
            cancelled += name
        }
    }

    @Test
    fun oneUniquePeriodicCheckThatNeedsANetwork() {
        val work = RecordingWork()
        repeat(3) { UpdateScheduler.apply(work, enabled = true) }
        assertEquals(setOf(UpdateScheduler.UNIQUE_WORK_NAME), work.enqueued.map { it.first }.toSet())
        // UPDATE keeps a single schedule under the unique name instead of stacking duplicates.
        assertTrue(work.enqueued.all { it.second == ExistingPeriodicWorkPolicy.UPDATE })
        val spec = work.enqueued.last().third.workSpec
        assertEquals(TimeUnit.MINUTES.toMillis(15), spec.intervalDuration)
        assertEquals(NetworkType.CONNECTED, spec.constraints.requiredNetworkType)
        assertEquals(BackoffPolicy.EXPONENTIAL, spec.backoffPolicy)
        assertEquals(TimeUnit.MINUTES.toMillis(15), spec.backoffDelayDuration)
        assertEquals(UpdateWorker::class.java.name, spec.workerClassName)
    }

    @Test
    fun turningAutomaticChecksOffCancelsTheSchedule() {
        val work = RecordingWork()
        UpdateScheduler.apply(work, enabled = false)
        assertEquals(listOf(UpdateScheduler.UNIQUE_WORK_NAME), work.cancelled)
        assertTrue(work.enqueued.isEmpty())
    }
}

class UpdateStateTest {
    private val metadata = parse(metadataJson())
    private val base = UpdateUiState(installedName = "1.4.0", installedCode = 11)

    @Test
    fun failuresMapToUnderstandableStates() {
        fun phase(kind: FailureKind, state: UpdateUiState = base) = UpdateStates.failed(state, UpdateException(kind, "x")).phase
        assertEquals(UpdatePhase.OFFLINE, phase(FailureKind.NO_INTERNET))
        assertEquals(UpdatePhase.OFFLINE, phase(FailureKind.TIMEOUT))
        assertEquals(UpdatePhase.FAILED, phase(FailureKind.RATE_LIMITED))
        assertEquals(UpdatePhase.VERIFICATION_FAILED, phase(FailureKind.CHECKSUM_MISMATCH))
        assertEquals(UpdatePhase.VERIFICATION_FAILED, phase(FailureKind.BAD_SIGNATURE))
        assertEquals(UpdatePhase.PERMISSION_REQUIRED, phase(FailureKind.PERMISSION_DENIED))
        assertEquals(UpdatePhase.INSTALL_FAILED, phase(FailureKind.INSTALL_FAILED))
        assertEquals(UpdatePhase.UNSUPPORTED, phase(FailureKind.UNSUPPORTED_ANDROID))
        assertEquals(UpdatePhase.FAILED, phase(FailureKind.REINSTALL_REQUIRED))
        assertEquals(UpdatePhase.AVAILABLE, phase(FailureKind.CANCELLED, base.copy(latest = metadata)))
        val cancelled = UpdateStates.failed(base.copy(latest = metadata), UpdateException(FailureKind.CANCELLED, "x"))
        assertNull(cancelled.failure)
        assertEquals(FailureKind.CANCELLED.userMessage, cancelled.message)
        FailureKind.entries.forEach { assertTrue(it.name, it.userMessage.isNotBlank()) }
    }

    @Test
    fun checkResultsUpdateTheState() {
        val available = UpdateStates.withResult(base, CheckResult.Available(metadata), snoozed = false)
        assertEquals(UpdatePhase.AVAILABLE, available.phase)
        assertTrue(available.updateAvailable)
        val upToDate = UpdateStates.withResult(base.copy(installedCode = 12), CheckResult.UpToDate(metadata), snoozed = true)
        assertEquals(UpdatePhase.UP_TO_DATE, upToDate.phase)
        assertFalse(upToDate.updateAvailable)
        assertFalse(upToDate.snoozed)
    }

    @Test
    fun updateNowContinuesOnlyOnceTheVerifiedFileIsReady() {
        val downloading = base.copy(latest = metadata, phase = UpdatePhase.DOWNLOADING, autoInstall = true)
        assertFalse(UpdateStates.shouldAutoInstall(downloading))
        assertFalse(UpdateStates.shouldAutoInstall(downloading.copy(phase = UpdatePhase.VERIFYING)))
        assertTrue(UpdateStates.shouldAutoInstall(downloading.copy(phase = UpdatePhase.READY_TO_INSTALL)))
        assertFalse(UpdateStates.shouldAutoInstall(downloading.copy(phase = UpdatePhase.READY_TO_INSTALL, autoInstall = false)))
        assertTrue(downloading.inFlow)
    }

    @Test
    fun everyPhaseHasASummary() {
        UpdatePhase.entries.forEach { phase ->
            assertTrue(phase.name, updateSummary(base.copy(phase = phase, latest = metadata)).first.isNotBlank())
        }
        assertEquals("No stable release published yet", updateSummary(base.copy(phase = UpdatePhase.FAILED, failure = FailureKind.NO_RELEASE)).first)
    }

    @Test
    fun installationOutcomesAreReported() {
        assertEquals(InstallOutcome.Succeeded, installOutcome(PackageInstaller.STATUS_SUCCESS, null))
        assertEquals(InstallOutcome.Cancelled, installOutcome(PackageInstaller.STATUS_FAILURE_ABORTED, null))
        listOf(
            PackageInstaller.STATUS_FAILURE, PackageInstaller.STATUS_FAILURE_BLOCKED, PackageInstaller.STATUS_FAILURE_CONFLICT,
            PackageInstaller.STATUS_FAILURE_INCOMPATIBLE, PackageInstaller.STATUS_FAILURE_INVALID, PackageInstaller.STATUS_FAILURE_STORAGE,
        ).forEach { status ->
            val outcome = installOutcome(status, "detail")
            assertTrue(outcome is InstallOutcome.Failed)
            assertTrue((outcome as InstallOutcome.Failed).reason.isNotBlank())
        }
        assertTrue((installOutcome(PackageInstaller.STATUS_FAILURE_CONFLICT, null) as InstallOutcome.Failed).reason.contains("Uninstall"))
    }
}

class ActiveVoiceSessionProtectionTest {
    private val group = SessionInfo(1, "group", "General", emptyList(), null, null, null)

    @Test
    fun installationWaitsForTheTalkButton() {
        assertEquals(InstallGate.WAIT_FOR_PTT, installGate(UiState(link = Link.CONNECTED, session = group, ptt = Ptt.TALKING)))
        assertEquals(InstallGate.WAIT_FOR_PTT, installGate(UiState(link = Link.CONNECTED, session = group, ptt = Ptt.REQUESTING)))
    }

    @Test
    fun anyLiveOrRecoveringConnectionNeedsExplicitConsent() {
        assertEquals(InstallGate.CONFIRM_DISCONNECT, installGate(UiState(link = Link.CONNECTED, session = group)))
        assertEquals(InstallGate.CONFIRM_DISCONNECT, installGate(UiState(link = Link.CONNECTED)))
        assertEquals(InstallGate.CONFIRM_DISCONNECT, installGate(UiState(link = Link.CONNECTING)))
        assertEquals(InstallGate.CONFIRM_DISCONNECT, installGate(UiState(link = Link.RECONNECTING)))
        // Background Listening keeps the connection live, so it is protected the same way.
        assertEquals(InstallGate.CONFIRM_DISCONNECT, installGate(UiState(link = Link.CONNECTED, backgroundListening = true)))
    }

    @Test
    fun noVoiceSessionInstallsDirectly() {
        assertEquals(InstallGate.ALLOWED, installGate(UiState()))
    }
}

class BackgroundListeningCompatibilityTest {
    @Test
    fun updateNotificationsUseTheirOwnChannelAndId() {
        assertNotEquals(NetVoiceService.STATUS_ID, UpdateNotifier.NOTIFICATION_ID)
        assertNotEquals(NetVoiceService.INVITATION_ID, UpdateNotifier.NOTIFICATION_ID)
        assertFalse(UpdateNotifier.CHANNEL_ID in setOf(NetVoiceService.STATUS_CHANNEL, NetVoiceService.INVITATION_CHANNEL))
        assertNotEquals(UpdateNotifier.ACTION_REMIND_LATER, UpdateNotifier.ACTION_OPEN_UPDATES)
        assertTrue(UpdateNotifier.ACTION_OPEN_UPDATES.startsWith("com.netvoice.app."))
    }

    @Test
    fun updateTrafficNeverTargetsTheLanServer() {
        // Update requests go only to GitHub over HTTPS; the voice protocol ports are untouched.
        assertEquals("github.com", UpdateConfig.metadataUrl(UpdateConfig.STABLE).host)
        assertEquals(6000, com.netvoice.app.protocol.Protocol.TCP_PORT)
        assertFalse(UrlPolicy.isApprovedHop(java.net.URL("https://192.168.100.46:6000/")))
        assertNotNull(UpdateConfig.WEBSITE)
        assertEquals("https://boyax18.github.io/NetVoice/", UpdateConfig.WEBSITE)
    }
}

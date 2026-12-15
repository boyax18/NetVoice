package com.netvoice.app.update

import android.content.SharedPreferences
import java.util.Base64
import java.util.concurrent.Callable
import java.util.concurrent.ExecutorService
import java.util.concurrent.Future

internal interface KeyValueStore {
    fun getLong(key: String, default: Long): Long
    fun putLong(key: String, value: Long)
    fun getBoolean(key: String, default: Boolean): Boolean
    fun putBoolean(key: String, value: Boolean)
    fun getString(key: String): String?
    fun putString(key: String, value: String?)
}

internal class PreferencesStore(private val prefs: SharedPreferences) : KeyValueStore {
    override fun getLong(key: String, default: Long) = prefs.getLong(key, default)
    override fun putLong(key: String, value: Long) = prefs.edit().putLong(key, value).apply()
    override fun getBoolean(key: String, default: Boolean) = prefs.getBoolean(key, default)
    override fun putBoolean(key: String, value: Boolean) = prefs.edit().putBoolean(key, value).apply()
    override fun getString(key: String): String? = prefs.getString(key, null)
    override fun putString(key: String, value: String?) {
        prefs.edit().apply { if (value == null) remove(key) else putString(key, value) }.apply()
    }
}

internal class MemoryStore : KeyValueStore {
    private val values = HashMap<String, Any>()
    override fun getLong(key: String, default: Long) = values[key] as? Long ?: default
    override fun putLong(key: String, value: Long) { values[key] = value }
    override fun getBoolean(key: String, default: Boolean) = values[key] as? Boolean ?: default
    override fun putBoolean(key: String, value: Boolean) { values[key] = value }
    override fun getString(key: String): String? = values[key] as? String
    override fun putString(key: String, value: String?) {
        if (value == null) values.remove(key) else values[key] = value
    }
}

/** Update preferences, kept in their own file so they never mix with the LAN client's settings. */
internal class UpdateStore(private val kv: KeyValueStore) {
    var autoCheck: Boolean
        get() = kv.getBoolean(AUTO_CHECK, true)
        set(value) = kv.putBoolean(AUTO_CHECK, value)
    var lastSuccessfulCheck: Long
        get() = kv.getLong(LAST_SUCCESS, 0)
        set(value) = kv.putLong(LAST_SUCCESS, value)
    var lastAttempt: Long
        get() = kv.getLong(LAST_ATTEMPT, 0)
        set(value) = kv.putLong(LAST_ATTEMPT, value)
    var notifiedVersionCode: Long
        get() = kv.getLong(NOTIFIED, 0)
        set(value) = kv.putLong(NOTIFIED, value)
    var remindVersionCode: Long
        get() = kv.getLong(REMIND_VERSION, 0)
        set(value) = kv.putLong(REMIND_VERSION, value)
    var remindAfter: Long
        get() = kv.getLong(REMIND_AFTER, 0)
        set(value) = kv.putLong(REMIND_AFTER, value)
    var pendingInstallVersionCode: Long
        get() = kv.getLong(PENDING_INSTALL, 0)
        set(value) = kv.putLong(PENDING_INSTALL, value)
    var notificationPermissionAsked: Boolean
        get() = kv.getBoolean(PERMISSION_ASKED, false)
        set(value) = kv.putBoolean(PERMISSION_ASKED, value)
    /** Installed versionCode seen at the previous start; a higher value now confirms a completed update. */
    var lastKnownVersionCode: Long
        get() = kv.getLong(LAST_KNOWN_VERSION, 0)
        set(value) = kv.putLong(LAST_KNOWN_VERSION, value)
    /** After GitHub rate-limits this network, automatic checks wait until this time (manual checks still run). */
    var retryNotBefore: Long
        get() = kv.getLong(RETRY_NOT_BEFORE, 0)
        set(value) = kv.putLong(RETRY_NOT_BEFORE, value)

    /** Honors `Retry-After` within [MIN_RATE_LIMIT_DELAY_MS, MAX_RATE_LIMIT_DELAY_MS]. */
    fun rateLimited(retryAfterSeconds: Long?, now: Long) {
        val requested = (retryAfterSeconds ?: 0).coerceIn(0, MAX_RATE_LIMIT_DELAY_MS / 1000) * 1000
        retryNotBefore = now + requested.coerceIn(MIN_RATE_LIMIT_DELAY_MS, MAX_RATE_LIMIT_DELAY_MS)
    }

    fun automaticCheckAllowed(now: Long) = autoCheck && now >= retryNotBefore

    /** Last verified release, kept with its signature and re-verified whenever it is loaded. */
    fun saveRelease(release: VerifiedRelease) {
        kv.putString(METADATA, Base64.getEncoder().encodeToString(release.metadataBytes))
        kv.putString(SIGNATURE, Base64.getEncoder().encodeToString(release.signatureBytes))
    }

    fun loadRelease(trust: TrustAnchors, channel: String): VerifiedRelease? {
        val metadata = kv.getString(METADATA) ?: return null
        val signature = kv.getString(SIGNATURE) ?: return null
        return try {
            UpdateChecker.verify(Base64.getDecoder().decode(metadata), Base64.getDecoder().decode(signature), trust, channel)
        } catch (e: UpdateException) {
            clearRelease()
            null
        } catch (e: IllegalArgumentException) {
            clearRelease()
            null
        }
    }

    fun clearRelease() {
        kv.putString(METADATA, null)
        kv.putString(SIGNATURE, null)
    }

    fun remindLater(versionCode: Long, now: Long) {
        remindVersionCode = versionCode
        remindAfter = now + REMIND_DELAY_MS
        notifiedVersionCode = 0
    }

    fun isSnoozed(versionCode: Long, now: Long) = versionCode == remindVersionCode && now < remindAfter

    companion object {
        const val PREFERENCES = "netvoice_updates"
        const val REMIND_DELAY_MS = 24L * 60 * 60 * 1000
        const val MIN_RATE_LIMIT_DELAY_MS = 15L * 60 * 1000
        const val MAX_RATE_LIMIT_DELAY_MS = 6L * 60 * 60 * 1000
        private const val RETRY_NOT_BEFORE = "retry_not_before"
        private const val AUTO_CHECK = "auto_check"
        private const val LAST_SUCCESS = "last_successful_check"
        private const val LAST_ATTEMPT = "last_attempt"
        private const val NOTIFIED = "notified_version_code"
        private const val REMIND_VERSION = "remind_version_code"
        private const val REMIND_AFTER = "remind_after"
        private const val PENDING_INSTALL = "pending_install_version_code"
        private const val PERMISSION_ASKED = "notification_permission_asked"
        private const val LAST_KNOWN_VERSION = "last_known_version_code"
        private const val METADATA = "latest_metadata"
        private const val SIGNATURE = "latest_signature"
    }
}

/** One notification per new version; "Remind Me Later" silences that version for a day. */
internal object NotificationPolicy {
    fun shouldNotify(available: Long, installed: Long, store: UpdateStore, now: Long): Boolean =
        store.autoCheck && available > installed && available != store.notifiedVersionCode && !store.isSnoozed(available, now)
}

/** Concurrent callers share one in-flight check instead of starting duplicates. */
internal class SingleFlight<T>(private val executor: ExecutorService) {
    private var inFlight: Future<T>? = null

    @Synchronized
    fun run(task: () -> T): Future<T> {
        inFlight?.takeIf { !it.isDone }?.let { return it }
        return executor.submit(Callable { task() }).also { inFlight = it }
    }

    @get:Synchronized
    val running: Boolean get() = inFlight?.isDone == false
}

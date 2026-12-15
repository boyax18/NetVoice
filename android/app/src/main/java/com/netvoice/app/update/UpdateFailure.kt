package com.netvoice.app.update

/** Why an update step failed. [retryable] failures are transient (network or GitHub availability). */
internal enum class FailureKind(val retryable: Boolean, val group: FailureGroup) {
    NO_INTERNET(true, FailureGroup.OFFLINE),
    TIMEOUT(true, FailureGroup.OFFLINE),
    SECURE_CONNECTION(true, FailureGroup.OFFLINE),
    RATE_LIMITED(true, FailureGroup.SOURCE),
    SERVER_ERROR(true, FailureGroup.SOURCE),
    NO_RELEASE(false, FailureGroup.SOURCE),
    MISSING_ASSET(false, FailureGroup.SOURCE),
    HTTP_ERROR(false, FailureGroup.SOURCE),
    NOT_CONFIGURED(false, FailureGroup.SOURCE),
    UNSUPPORTED_METADATA(false, FailureGroup.SOURCE),
    UNAPPROVED_SOURCE(false, FailureGroup.VERIFICATION),
    INVALID_METADATA(false, FailureGroup.VERIFICATION),
    BAD_SIGNATURE(false, FailureGroup.VERIFICATION),
    UNTRUSTED_KEY(false, FailureGroup.VERIFICATION),
    WRONG_PACKAGE(false, FailureGroup.VERIFICATION),
    UNTRUSTED_SIGNER(false, FailureGroup.VERIFICATION),
    DOWNGRADE(false, FailureGroup.VERIFICATION),
    VERSION_MISMATCH(false, FailureGroup.VERIFICATION),
    TOO_LARGE(false, FailureGroup.VERIFICATION),
    SIZE_MISMATCH(false, FailureGroup.VERIFICATION),
    CHECKSUM_MISMATCH(false, FailureGroup.VERIFICATION),
    INVALID_APK(false, FailureGroup.VERIFICATION),
    UNSUPPORTED_ANDROID(false, FailureGroup.UNSUPPORTED),
    STORAGE(false, FailureGroup.LOCAL),
    CANCELLED(false, FailureGroup.LOCAL),
    BUSY(false, FailureGroup.LOCAL),
    REINSTALL_REQUIRED(false, FailureGroup.LOCAL),
    PERMISSION_DENIED(false, FailureGroup.PERMISSION),
    INSTALL_FAILED(false, FailureGroup.INSTALL),
    ;

    /** Plain-language explanation with the next step the user can take. */
    val userMessage: String
        get() = when (this) {
            NO_INTERNET -> "No internet connection. Update checks need Wi-Fi with internet or mobile data. " +
                "Voice communication on the local network is not affected."
            TIMEOUT -> "GitHub did not respond in time. Check the internet connection and try again."
            SECURE_CONNECTION -> "A secure connection to GitHub could not be made. If this Wi-Fi needs a sign-in " +
                "page, sign in or use mobile data, then try again."
            RATE_LIMITED -> "GitHub is limiting requests from this network. NetVoice will try again later."
            SERVER_ERROR -> "GitHub is temporarily unavailable. Try again later."
            NO_RELEASE -> "No stable NetVoice release with update information has been published yet."
            MISSING_ASSET -> "The latest release is missing a required file. Try again later."
            HTTP_ERROR -> "The update server gave an unexpected response. Try again later."
            NOT_CONFIGURED -> "This build has no update verification keys, so automatic updates are unavailable. " +
                "Install NetVoice from the official website."
            UNSUPPORTED_METADATA -> "This release needs a newer updater. Download NetVoice from the official website."
            UNAPPROVED_SOURCE -> "The update was redirected to an unapproved location and was blocked."
            INVALID_METADATA -> "The release information is invalid and was rejected."
            BAD_SIGNATURE -> "The release information failed its signature check and was rejected."
            UNTRUSTED_KEY -> "The release information is signed by an unknown key and was rejected."
            WRONG_PACKAGE -> "The downloaded file is not NetVoice and was deleted."
            UNTRUSTED_SIGNER -> "The update is not signed with the official NetVoice key and was rejected."
            DOWNGRADE -> "The offered version is not newer than the installed version and was rejected."
            VERSION_MISMATCH -> "The downloaded app does not match the release information and was deleted."
            TOO_LARGE -> "The update is larger than allowed and was rejected."
            SIZE_MISMATCH -> "The download was incomplete. Tap Update Now to try again."
            CHECKSUM_MISMATCH -> "The download was corrupted or modified (checksum mismatch) and was deleted. " +
                "Tap Update Now to try again."
            INVALID_APK -> "The downloaded file could not be read as an Android app and was deleted."
            UNSUPPORTED_ANDROID -> "This update needs a newer Android version than this phone has."
            STORAGE -> "There is not enough free storage for the update. Free some space and try again."
            CANCELLED -> "Download cancelled."
            BUSY -> "An update action is already running."
            REINSTALL_REQUIRED -> "This copy of NetVoice is signed with a different key than official releases (for " +
                "example NetVoice 1.3.0 or a development build), so Android cannot update it in place. Uninstall it, " +
                "then install NetVoice from the official website. Uninstalling removes the saved username and server address."
            PERMISSION_DENIED -> "Allow NetVoice to install apps, then tap Install update. " +
                "You can also download NetVoice from the official website."
            INSTALL_FAILED -> "Android could not install the update."
        }
}

internal enum class FailureGroup { OFFLINE, SOURCE, VERIFICATION, UNSUPPORTED, LOCAL, PERMISSION, INSTALL }

internal class UpdateException(
    val kind: FailureKind,
    message: String,
    cause: Throwable? = null,
    val retryAfterSeconds: Long? = null,
) : Exception(message, cause)

internal fun ByteArray.toHex(): String {
    val digits = "0123456789abcdef"
    val out = CharArray(size * 2)
    for (i in indices) {
        val v = this[i].toInt() and 0xFF
        out[i * 2] = digits[v ushr 4]
        out[i * 2 + 1] = digits[v and 0x0F]
    }
    return String(out)
}

internal fun sha256(bytes: ByteArray): ByteArray = java.security.MessageDigest.getInstance("SHA-256").digest(bytes)

internal val SHA256_HEX = Regex("^[0-9a-f]{64}$")

package com.netvoice.app.update

import com.netvoice.app.BuildConfig
import java.net.MalformedURLException
import java.net.URL
import java.util.Locale

/**
 * Fixed update source. Application updates are the only internet traffic NetVoice makes; they never use the
 * Wi-Fi-bound LAN voice sockets and never need the NetVoice server.
 */
internal object UpdateConfig {
    const val PACKAGE_NAME = "com.netvoice.app"
    const val OWNER = "boyax18"
    const val REPOSITORY = "NetVoice"
    const val APK_NAME = "netvoice.apk"
    const val METADATA_NAME = "version.json"
    const val SIGNATURE_NAME = "version.json.sig"
    const val STABLE = "stable"
    const val TEST = "test"

    /** Prerelease tag used only for controlled update tests. It is never the latest stable release. */
    const val TEST_TAG = "update-test"

    const val MAX_METADATA_BYTES = 64 * 1024
    const val MAX_SIGNATURE_BYTES = 4 * 1024
    const val MAX_APK_BYTES = 100L * 1024 * 1024
    const val MAX_RELEASE_NOTES = 8000
    const val CONNECT_TIMEOUT_MS = 15_000
    const val READ_TIMEOUT_MS = 30_000
    const val MAX_REDIRECTS = 5

    /** Build-time channel: `stable` for official releases, `test` only for the isolated update-test fixtures. */
    val channel: String get() = BuildConfig.UPDATE_CHANNEL

    private const val RELEASES = "https://github.com/$OWNER/$REPOSITORY/releases"

    fun metadataUrl(channel: String): URL = URL(
        when (channel) {
            STABLE -> "$RELEASES/latest/download/$METADATA_NAME"
            TEST -> "$RELEASES/download/$TEST_TAG/$METADATA_NAME"
            else -> throw UpdateException(FailureKind.NOT_CONFIGURED, "Unknown update channel")
        },
    )

    fun signatureUrlForTag(tag: String): URL = URL("$RELEASES/download/$tag/$SIGNATURE_NAME")

    fun apkUrlForTag(tag: String): String = "$RELEASES/download/$tag/$APK_NAME"

    const val WEBSITE = "https://boyax18.github.io/NetVoice/"
}

/** Every request and every redirect hop must stay on GitHub's release hosts for this repository. */
internal object UrlPolicy {
    private const val REPO_RELEASES = "/boyax18/netvoice/releases/"
    private val ASSET_HOSTS = setOf("release-assets.githubusercontent.com", "objects.githubusercontent.com")
    private val TAG = Regex("[0-9A-Za-z._-]{1,64}")
    private val TAG_PATH = Regex("^/boyax18/NetVoice/releases/download/([0-9A-Za-z._-]{1,64})/[^/]+$", RegexOption.IGNORE_CASE)
    private val APK_PATH = Regex("^/boyax18/NetVoice/releases/download/[0-9A-Za-z._-]{1,64}/netvoice\\.apk$")

    fun isApprovedHop(url: URL): Boolean {
        if (url.protocol != "https") return false
        if (url.userInfo != null) return false
        if (url.port != -1 && url.port != 443) return false
        val path = url.path ?: return false
        if (path.isEmpty() || path.contains("..") || path.contains("//") || path.contains('\\') || path.contains('%')) {
            return false
        }
        return when (url.host.lowercase(Locale.ROOT)) {
            "github.com" -> path.lowercase(Locale.ROOT).startsWith(REPO_RELEASES)
            in ASSET_HOSTS -> path.startsWith("/github-production-release-asset")
            else -> false
        }
    }

    /** The APK location published in signed metadata must be this repository's tagged release asset. */
    fun isOfficialApkUrl(url: String): Boolean {
        val parsed = parse(url) ?: return false
        return parsed.protocol == "https" && parsed.host == "github.com" && parsed.port == -1 &&
            parsed.userInfo == null && parsed.query == null && parsed.ref == null && APK_PATH.matches(parsed.path)
    }

    /** Release tag named by a `github.com/.../releases/download/<tag>/<file>` hop, if this hop is one. */
    fun tagOf(url: URL): String? =
        if (url.host.equals("github.com", ignoreCase = true)) TAG_PATH.find(url.path)?.groupValues?.get(1) else null

    fun apkTag(apkUrl: String): String? = parse(apkUrl)?.let(::tagOf)?.takeIf { TAG.matches(it) }

    fun resolve(current: URL, location: String?): URL? {
        if (location.isNullOrBlank()) return null
        return try {
            URL(current, location)
        } catch (e: MalformedURLException) {
            null
        }
    }

    private fun parse(url: String): URL? = try {
        URL(url)
    } catch (e: MalformedURLException) {
        null
    }
}

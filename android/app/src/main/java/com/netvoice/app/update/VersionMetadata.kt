package com.netvoice.app.update

import org.json.JSONException
import org.json.JSONObject
import java.time.Instant
import java.time.format.DateTimeParseException

/** Signed release description published as `version.json` next to `netvoice.apk` (schema 1). */
internal data class VersionMetadata(
    val schemaVersion: Int,
    val channel: String,
    val packageName: String,
    val versionName: String,
    val versionCode: Long,
    val minSdk: Int,
    val apkUrl: String,
    val apkSize: Long,
    val apkSha256: String,
    val signingCertSha256: String,
    val publishedAt: Instant,
    val releaseNotes: String,
) {
    companion object {
        const val SCHEMA_VERSION = 1
        private val VERSION_NAME = Regex("^\\d{1,4}\\.\\d{1,4}\\.\\d{1,4}(-[0-9A-Za-z.]{1,20})?$")
        private const val MAX_VERSION_CODE = 2_100_000_000L

        /** Parses metadata whose signature has already been verified, and rejects anything outside policy. */
        fun parse(bytes: ByteArray, expectedChannel: String, trust: TrustAnchors): VersionMetadata {
            val json = try {
                JSONObject(String(bytes, Charsets.UTF_8))
            } catch (e: JSONException) {
                throw invalid("Metadata is not a JSON object")
            }
            val schema = json.integer("schema_version")
            if (schema != SCHEMA_VERSION.toLong()) {
                throw UpdateException(FailureKind.UNSUPPORTED_METADATA, "Metadata schema $schema is not supported")
            }
            val channel = json.text("channel")
            if (channel != expectedChannel) throw invalid("Metadata is for the $channel channel")
            val packageName = json.text("package_name")
            if (packageName != UpdateConfig.PACKAGE_NAME) {
                throw UpdateException(FailureKind.WRONG_PACKAGE, "Metadata is for package $packageName")
            }
            val versionCode = json.integer("version_code")
            if (versionCode !in 1..MAX_VERSION_CODE) throw invalid("version_code out of range")
            val versionName = json.text("version_name")
            if (!VERSION_NAME.matches(versionName)) throw invalid("version_name is malformed")
            // Stable releases never carry a prerelease suffix such as 1.4.0-test.2.
            if (channel == UpdateConfig.STABLE && versionName.contains('-')) throw invalid("Stable release has a prerelease version")
            val minSdk = json.integer("min_sdk")
            if (minSdk !in 1..1000) throw invalid("min_sdk out of range")
            val apkUrl = json.text("apk_url")
            if (!UrlPolicy.isOfficialApkUrl(apkUrl)) {
                throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "APK location is not an approved release asset")
            }
            val apkSize = json.integer("apk_size")
            if (apkSize < 1) throw invalid("apk_size out of range")
            if (apkSize > UpdateConfig.MAX_APK_BYTES) throw UpdateException(FailureKind.TOO_LARGE, "APK exceeds the size limit")
            val apkSha256 = json.text("apk_sha256")
            if (!SHA256_HEX.matches(apkSha256)) throw invalid("apk_sha256 is malformed")
            val certificate = json.text("signing_cert_sha256")
            if (!SHA256_HEX.matches(certificate)) throw invalid("signing_cert_sha256 is malformed")
            if (certificate !in trust.apkCertificates) {
                throw UpdateException(FailureKind.UNTRUSTED_SIGNER, "Release names an unapproved signing certificate")
            }
            val publishedAt = try {
                Instant.parse(json.text("published_at"))
            } catch (e: DateTimeParseException) {
                throw invalid("published_at is not an ISO-8601 instant")
            }
            val notes = json.text("release_notes")
            if (notes.length > UpdateConfig.MAX_RELEASE_NOTES) throw invalid("release_notes is too long")
            return VersionMetadata(
                schema.toInt(), channel, packageName, versionName, versionCode, minSdk.toInt(), apkUrl, apkSize,
                apkSha256, certificate, publishedAt, notes,
            )
        }

        private fun invalid(message: String) = UpdateException(FailureKind.INVALID_METADATA, message)

        private fun JSONObject.text(name: String): String =
            opt(name) as? String ?: throw invalid("Missing or non-text field $name")

        private fun JSONObject.integer(name: String): Long = when (val value = opt(name)) {
            is Int -> value.toLong()
            is Long -> value
            else -> throw invalid("Missing or non-integer field $name")
        }
    }
}

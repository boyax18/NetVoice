package com.netvoice.app.update

internal sealed interface CheckResult {
    val latest: VersionMetadata

    data class UpToDate(override val latest: VersionMetadata) : CheckResult
    data class Available(override val latest: VersionMetadata) : CheckResult
    data class Unsupported(override val latest: VersionMetadata) : CheckResult
}

/** Verified metadata together with the raw signed bytes, so a cached copy can be re-verified later. */
internal class VerifiedRelease(val metadata: VersionMetadata, val metadataBytes: ByteArray, val signatureBytes: ByteArray)

/**
 * Downloads `version.json` and its detached signature, verifies the signature against the compiled trust
 * anchors before parsing, and compares versionCode values (never version-name strings). Needs only an
 * internet connection: no NetVoice server, username, server address or voice session.
 */
internal class UpdateChecker(
    private val http: UpdateHttp,
    private val trust: TrustAnchors,
    private val channel: String,
) {
    fun fetchVerified(): VerifiedRelease {
        if (!trust.configured) throw UpdateException(FailureKind.NOT_CONFIGURED, "No update trust anchors in this build")
        val metadata = http.fetch(UpdateConfig.metadataUrl(channel), UpdateConfig.MAX_METADATA_BYTES, FailureKind.NO_RELEASE)
        // Fetch the signature from the same tagged release the metadata came from, so a release published between
        // the two requests cannot pair one release's metadata with another's signature.
        val tag = metadata.hops.firstNotNullOfOrNull(UrlPolicy::tagOf)
            ?: throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "Metadata did not come from a tagged release")
        val signature = http.fetch(UpdateConfig.signatureUrlForTag(tag), UpdateConfig.MAX_SIGNATURE_BYTES, FailureKind.MISSING_ASSET)
        val verified = verify(metadata.bytes, signature.bytes, trust, channel)
        if (UrlPolicy.apkTag(verified.metadata.apkUrl) != tag) {
            throw UpdateException(FailureKind.INVALID_METADATA, "Metadata points to a different release than its own")
        }
        return verified
    }

    fun check(installedVersionCode: Long, deviceSdk: Int): Pair<CheckResult, VerifiedRelease> {
        val release = fetchVerified()
        return classify(release.metadata, installedVersionCode, deviceSdk) to release
    }

    companion object {
        fun verify(metadata: ByteArray, signature: ByteArray, trust: TrustAnchors, channel: String): VerifiedRelease {
            MetadataSignature.verify(metadata, signature, trust)
            return VerifiedRelease(VersionMetadata.parse(metadata, channel, trust), metadata, signature)
        }

        /** An equal or lower versionCode is never offered, so a downgrade can never be presented as an update. */
        fun classify(latest: VersionMetadata, installedVersionCode: Long, deviceSdk: Int): CheckResult = when {
            latest.versionCode <= installedVersionCode -> CheckResult.UpToDate(latest)
            latest.minSdk > deviceSdk -> CheckResult.Unsupported(latest)
            else -> CheckResult.Available(latest)
        }
    }
}

package com.netvoice.app.update

import com.netvoice.app.BuildConfig
import org.json.JSONException
import org.json.JSONObject
import java.security.GeneralSecurityException
import java.security.KeyFactory
import java.security.PublicKey
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.X509EncodedKeySpec
import java.util.Base64

/**
 * Public trust anchors compiled into the app from `release/trust/`: release-metadata verification keys
 * (by key id) and the SHA-256 fingerprints of the approved APK signing certificates. No private key or
 * secret is ever part of the app.
 */
internal class TrustAnchors(val metadataKeys: Map<String, PublicKey>, val apkCertificates: Set<String>) {
    val configured: Boolean get() = metadataKeys.isNotEmpty() && apkCertificates.isNotEmpty()

    companion object {
        /** DER header of SEQUENCE{SEQUENCE{id-ecPublicKey, prime256v1}, BIT STRING(65-byte uncompressed point)}. */
        private val P256_SPKI_PREFIX = byteArrayOf(
            0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86.toByte(), 0x48, 0xce.toByte(), 0x3d, 0x02, 0x01,
            0x06, 0x08, 0x2a, 0x86.toByte(), 0x48, 0xce.toByte(), 0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00, 0x04,
        )
        private const val P256_SPKI_LENGTH = 91

        /** [keys] is `keyId:base64(SubjectPublicKeyInfo);…`, [certificates] is `sha256hex;…`. */
        fun parse(keys: String, certificates: String): TrustAnchors {
            val parsedKeys = keys.split(';').map { it.trim() }.filter { it.isNotEmpty() }.associate { entry ->
                val parts = entry.split(':', limit = 2)
                require(parts.size == 2) { "Malformed metadata key entry" }
                val der = Base64.getDecoder().decode(parts[1])
                val id = sha256(der).toHex()
                require(id == parts[0].lowercase()) { "Metadata key id does not match its key" }
                // Exactly an uncompressed point on the named curve prime256v1 (other 256-bit curves are refused).
                require(der.size == P256_SPKI_LENGTH && der.copyOf(P256_SPKI_PREFIX.size).contentEquals(P256_SPKI_PREFIX)) {
                    "Metadata key must be an EC P-256 SubjectPublicKeyInfo"
                }
                val key = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(der))
                require(key is ECPublicKey) { "Metadata key must be EC P-256" }
                id to key
            }
            val certs = certificates.split(';').map { it.trim().lowercase() }.filter { it.isNotEmpty() }
            require(certs.all { SHA256_HEX.matches(it) }) { "Malformed certificate fingerprint" }
            return TrustAnchors(parsedKeys, certs.toSet())
        }

        /** The anchors compiled into this build; empty (updates disabled) when they fail to parse. */
        val compiled: TrustAnchors by lazy {
            try {
                parse(BuildConfig.UPDATE_METADATA_KEYS, BuildConfig.UPDATE_APK_CERTIFICATES)
            } catch (e: IllegalArgumentException) {
                TrustAnchors(emptyMap(), emptySet())
            } catch (e: GeneralSecurityException) {
                TrustAnchors(emptyMap(), emptySet())
            }
        }
    }
}

/**
 * Detached signature over the exact bytes of `version.json` (documented in documentation/RELEASE.md):
 * `{"format":"netvoice-metadata-signature","version":1,"algorithm":"ECDSA_P256_SHA256","key_id":…,"signature":…}`
 * where `key_id` is the lowercase hex SHA-256 of the signer's SubjectPublicKeyInfo and `signature` is the
 * base64 DER ECDSA signature.
 */
internal object MetadataSignature {
    const val FORMAT = "netvoice-metadata-signature"
    const val ALGORITHM = "ECDSA_P256_SHA256"
    private const val MAX_DER_SIGNATURE = 80

    /** Verifies before anything in the metadata is parsed or trusted. */
    fun verify(metadata: ByteArray, signatureFile: ByteArray, trust: TrustAnchors) {
        if (trust.metadataKeys.isEmpty()) throw UpdateException(FailureKind.NOT_CONFIGURED, "No trusted metadata keys")
        val document = try {
            JSONObject(String(signatureFile, Charsets.UTF_8))
        } catch (e: JSONException) {
            throw UpdateException(FailureKind.BAD_SIGNATURE, "Signature file is not valid JSON", e)
        }
        if (document.opt("format") != FORMAT || document.opt("version") != 1) {
            throw UpdateException(FailureKind.BAD_SIGNATURE, "Unknown signature format")
        }
        if (document.opt("algorithm") != ALGORITHM) {
            throw UpdateException(FailureKind.BAD_SIGNATURE, "Unsupported signature algorithm")
        }
        val keyId = (document.opt("key_id") as? String)?.lowercase()
            ?: throw UpdateException(FailureKind.BAD_SIGNATURE, "Missing key id")
        val key = trust.metadataKeys[keyId]
            ?: throw UpdateException(FailureKind.UNTRUSTED_KEY, "Metadata signed by untrusted key $keyId")
        val signature = try {
            Base64.getDecoder().decode(document.opt("signature") as? String ?: "")
        } catch (e: IllegalArgumentException) {
            throw UpdateException(FailureKind.BAD_SIGNATURE, "Signature is not base64", e)
        }
        if (signature.isEmpty() || signature.size > MAX_DER_SIGNATURE) {
            throw UpdateException(FailureKind.BAD_SIGNATURE, "Signature has an invalid length")
        }
        val valid = try {
            Signature.getInstance("SHA256withECDSA").run {
                initVerify(key)
                update(metadata)
                verify(signature)
            }
        } catch (e: GeneralSecurityException) {
            false
        }
        if (!valid) throw UpdateException(FailureKind.BAD_SIGNATURE, "Metadata signature does not verify")
    }
}

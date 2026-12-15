package com.netvoice.app.net

import android.annotation.SuppressLint
import com.netvoice.app.BuildConfig
import com.netvoice.app.protocol.Protocol
import com.netvoice.app.protocol.Validation
import java.io.ByteArrayInputStream
import java.io.EOFException
import java.io.IOException
import java.net.Inet4Address
import java.net.Socket
import java.net.SocketException
import java.net.SocketTimeoutException
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.CertificateExpiredException
import java.security.cert.CertificateFactory
import java.security.cert.CertificateNotYetValidException
import java.security.cert.CertificateParsingException
import java.security.cert.X509Certificate
import java.util.Base64
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLEngine
import javax.net.ssl.SSLSocket
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509ExtendedTrustManager
import javax.net.ssl.X509TrustManager

/** Why the secure control channel could not be established (protocol/README.md §2.1). */
enum class SecureFailure {
    /** The server's certificate is not a valid NetVoice server certificate for the address entered. */
    IDENTITY,
    /** The server did not answer with TLS: an older, unencrypted NetVoice server (1.3.0) or another service. */
    INCOMPATIBLE,
    /** TLS could not agree on a version or cipher suite, or the handshake failed in another way. */
    ENCRYPTION,
}

/** The specific reason for an [SecureFailure.IDENTITY] failure, used for the error text. */
enum class IdentityProblem {
    NO_TRUST_ANCHOR, UNTRUSTED, WRONG_ADDRESS, EXPIRED, NOT_YET_VALID, NOT_A_SERVER_CERTIFICATE,
    /** The server's public key is on the withdrawn-key list compiled into this build (for example after a compromise). */
    WITHDRAWN,
}

class SecureChannelException(
    val failure: SecureFailure,
    val identity: IdentityProblem? = null,
    message: String,
    cause: Throwable? = null,
) : IOException(message, cause)

/** The network failed while the TLS handshake was running (a reset or close, not a TLS or certificate error). */
class HandshakeInterruptedException(cause: Throwable) : IOException("secure handshake interrupted", cause)

/** Negotiated parameters of an established control channel, for the UI and diagnostics. */
class SecureSession(val protocol: String, val cipherSuite: String)

/** The NetVoice Communication CA certificate(s) compiled into this build from release/trust/ (public data only). */
object CommunicationTrust {
    /** Parses `base64(DER);…`; only CA certificates are kept. Never throws: a broken field trusts nothing. */
    fun parse(field: String): List<X509Certificate> = try {
        val factory = CertificateFactory.getInstance("X.509")
        field.split(';').map { it.trim() }.filter { it.isNotEmpty() }.map {
            factory.generateCertificate(ByteArrayInputStream(Base64.getDecoder().decode(it))) as X509Certificate
        }.filter { it.basicConstraints >= 0 }
    } catch (e: GeneralSecurityException) {
        emptyList()
    } catch (e: IllegalArgumentException) {
        emptyList()
    } catch (e: ClassCastException) {
        emptyList()
    }

    val compiled: List<X509Certificate> by lazy { parse(BuildConfig.COMM_CA_CERTIFICATES) }

    /**
     * Parses the withdrawn-key list `hex;hex;…` (release/trust/netvoice-comm-denied-keys.txt, validated by the
     * build): each value is the lowercase hex SHA-256 of a DER SubjectPublicKeyInfo. Never throws.
     */
    fun parseWithdrawn(field: String): Set<String> =
        field.split(';').map { it.trim().lowercase() }.filter { WITHDRAWN_KEY.matches(it) }.toSet()

    val withdrawn: Set<String> by lazy { parseWithdrawn(BuildConfig.COMM_DENIED_KEYS) }

    /** The value a withdrawn-key list holds for [certificate]: SHA-256 of its DER SubjectPublicKeyInfo, lowercase hex. */
    fun publicKeySha256(certificate: X509Certificate): String =
        MessageDigest.getInstance("SHA-256").digest(certificate.publicKey.encoded).joinToString("") { "%02x".format(it) }

    private val WITHDRAWN_KEY = Regex("[0-9a-f]{64}")
}

/**
 * TLS client for the NetVoice control channel (protocol/README.md §2.1, SECURITY_ARCHITECTURE.md §6.1):
 * TLS 1.3, or TLS 1.2 with ECDHE and AEAD cipher suites only; trust only in the NetVoice Communication CA
 * certificates given here (no system or user CAs); and a server certificate that is valid now, carries the
 * serverAuth extended key usage, is not a CA, and names the exact IPv4 address entered as an iPAddress
 * subjectAltName. Public keys on the [withdrawn] list are refused, both as a server key and as a CA (which is then
 * not trusted at all). Every connection gets a fresh SSLContext, so each one runs a full handshake and certificate
 * check. There is no plaintext or unverified fallback: any failure is an exception and the socket is closed.
 */
class SecureChannel(trusted: List<X509Certificate>, private val withdrawn: Set<String> = emptySet()) {
    private val anchors = trusted.filter { CommunicationTrust.publicKeySha256(it) !in withdrawn }

    private val platform: X509TrustManager? by lazy {
        if (anchors.isEmpty()) return@lazy null
        val store = KeyStore.getInstance(KeyStore.getDefaultType()).apply { load(null, null) }
        anchors.forEachIndexed { index, certificate -> store.setCertificateEntry("netvoice-communication-ca-$index", certificate) }
        val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(store) }
        factory.trustManagers.filterIsInstance<X509TrustManager>().first()
    }

    val configured: Boolean get() = anchors.isNotEmpty()

    /**
     * Runs the TLS handshake over the connected [socket] for the server at [host]. Returns the TLS socket only
     * after every check has passed and before anything has been sent through it. On failure the socket is
     * closed and a [SecureChannelException], [HandshakeInterruptedException] or [SocketTimeoutException] is thrown.
     */
    fun handshake(socket: Socket, host: Inet4Address, port: Int, timeoutMs: Int = Protocol.TLS_HANDSHAKE_TIMEOUT_MS): SSLSocket {
        val base = platform ?: run {
            socket.closeQuietly()
            throw SecureChannelException(SecureFailure.IDENTITY, IdentityProblem.NO_TRUST_ANCHOR,
                "no NetVoice Communication CA is configured in this build")
        }
        val trust = ServerTrust(base, host, withdrawn)
        val ssl = try {
            val context = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }
            (context.socketFactory.createSocket(socket, host.hostAddress, port, true) as SSLSocket).apply {
                useClientMode = true
                val parameters = sslParameters
                parameters.protocols = PROTOCOLS.filter { it in supportedProtocols }.toTypedArray()
                parameters.cipherSuites = CIPHER_SUITES.filter { it in supportedCipherSuites }.toTypedArray()
                sslParameters = parameters
                soTimeout = timeoutMs
            }
        } catch (e: GeneralSecurityException) {
            socket.closeQuietly()
            throw SecureChannelException(SecureFailure.ENCRYPTION, message = "TLS is unavailable: ${e.message}", cause = e)
        }
        try {
            ssl.startHandshake()
            val session = ssl.session
            if (session.protocol !in PROTOCOLS || session.cipherSuite !in CIPHER_SUITES) {
                throw SecureChannelException(SecureFailure.ENCRYPTION,
                    message = "negotiated ${session.protocol} ${session.cipherSuite}, which NetVoice does not allow")
            }
            // Checked again on the session itself, whatever path the platform took during the handshake.
            val leaf = session.peerCertificates.firstOrNull() as? X509Certificate
                ?: throw SecureChannelException(SecureFailure.IDENTITY, IdentityProblem.UNTRUSTED, "no server certificate")
            ServerIdentity.problem(leaf, host, withdrawn)?.let { throw SecureChannelException(SecureFailure.IDENTITY, it, it.name) }
            ssl.soTimeout = 0
            return ssl
        } catch (e: IOException) {
            ssl.closeQuietly()
            throw classify(e, trust.problem)
        }
    }

    /**
     * Wraps the platform's PKIX trust manager (anchored only in [anchors]) with the NetVoice identity checks. It
     * never relaxes validation: it always runs the platform check and adds stricter ones around it.
     */
    @SuppressLint("CustomX509TrustManager")
    private class ServerTrust(
        private val base: X509TrustManager,
        private val host: Inet4Address,
        private val withdrawn: Set<String>,
    ) : X509ExtendedTrustManager() {
        @Volatile var problem: IdentityProblem? = null

        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) = check(chain, authType)
        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String, socket: Socket?) = check(chain, authType)
        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String, engine: SSLEngine?) = check(chain, authType)

        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) = refuseClient()
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String, socket: Socket?) = refuseClient()
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String, engine: SSLEngine?) = refuseClient()

        override fun getAcceptedIssuers(): Array<X509Certificate> = base.acceptedIssuers

        private fun refuseClient(): Nothing = throw CertificateException("NetVoice clients do not accept connections")

        private fun check(chain: Array<X509Certificate>, authType: String) {
            val leaf = chain.firstOrNull() ?: reject(IdentityProblem.UNTRUSTED)
            // Validity first, so an expired certificate or a wrong phone clock is reported as such.
            try {
                leaf.checkValidity()
            } catch (e: CertificateExpiredException) {
                reject(IdentityProblem.EXPIRED, e)
            } catch (e: CertificateNotYetValidException) {
                reject(IdentityProblem.NOT_YET_VALID, e)
            }
            // Chain to a NetVoice Communication CA (signatures, validity, CA constraints). The address is
            // checked below against the iPAddress names only, never the common name.
            try {
                base.checkServerTrusted(chain, authType)
            } catch (e: CertificateException) {
                // The platform also refuses a leaf whose extended key usage excludes serverAuth (V-04): name that
                // reason. Either way the connection is refused here.
                reject(if (ServerIdentity.excludesServerAuth(leaf)) IdentityProblem.NOT_A_SERVER_CERTIFICATE else IdentityProblem.UNTRUSTED, e)
            }
            ServerIdentity.problem(leaf, host, withdrawn)?.let { reject(it) }
        }

        private fun reject(reason: IdentityProblem, cause: Throwable? = null): Nothing {
            problem = reason
            throw CertificateException("NetVoice server identity check failed: $reason", cause)
        }
    }

    companion object {
        val PROTOCOLS = listOf("TLSv1.3", "TLSv1.2")
        /** TLS 1.3 suites, then the TLS 1.2 ECDHE + AEAD suites of protocol/README.md §2.1. */
        val CIPHER_SUITES = listOf(
            "TLS_AES_128_GCM_SHA256",
            "TLS_AES_256_GCM_SHA384",
            "TLS_CHACHA20_POLY1305_SHA256",
            "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256",
            "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384",
            "TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256",
            "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
            "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
            "TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256",
        )

        /**
         * A server that answers a ClientHello with something other than TLS: BoringSSL through Conscrypt's file-descriptor
         * socket (WRONG_VERSION_NUMBER), Conscrypt's engine socket, the default on recent Android (seen on API 37
         * against server 1.3.0: "Unable to parse TLS packet header"), and the JDK (JVM tests).
         */
        private val NOT_TLS = listOf(
            "WRONG_VERSION_NUMBER", "Unable to parse TLS packet header",
            "Unsupported or unrecognized SSL message", "plaintext connection",
        )
        private val NETWORK = listOf(
            "I/O error during system call", "Connection reset", "Broken pipe", "Connection closed by peer",
            "Remote host terminated the handshake", "peer shut down incorrectly", "ECONNRESET", "EPIPE",
        )

        /** Maps a handshake exception to what it means for the user; see [handshake]. */
        internal fun classify(error: IOException, identity: IdentityProblem?): IOException {
            if (error is SecureChannelException) return error
            if (identity != null) {
                return SecureChannelException(SecureFailure.IDENTITY, identity, identity.name, error)
            }
            val chain = generateSequence(error as Throwable) { it.cause }.take(8).toList()
            chain.firstOrNull { it is SocketTimeoutException }?.let { return it as SocketTimeoutException }
            val text = chain.joinToString(" | ") { it.message.orEmpty() }
            if (NOT_TLS.any { it in text }) {
                return SecureChannelException(SecureFailure.INCOMPATIBLE, message = "the server did not answer with TLS", cause = error)
            }
            if (chain.any { it is EOFException || it is SocketException } || NETWORK.any { it in text }) {
                return HandshakeInterruptedException(error)
            }
            return SecureChannelException(SecureFailure.ENCRYPTION, message = "TLS handshake failed", cause = error)
        }
    }
}

/** The NetVoice-specific checks on a server certificate (beyond the PKIX chain check). */
internal object ServerIdentity {
    private const val SERVER_AUTH = "1.3.6.1.5.5.7.3.1"
    private const val IP_ADDRESS_NAME = 7

    fun problem(leaf: X509Certificate, host: Inet4Address, withdrawn: Set<String> = emptySet()): IdentityProblem? {
        if (CommunicationTrust.publicKeySha256(leaf) in withdrawn) return IdentityProblem.WITHDRAWN
        if (leaf.basicConstraints >= 0) return IdentityProblem.NOT_A_SERVER_CERTIFICATE
        val usages = try {
            leaf.extendedKeyUsage
        } catch (e: CertificateParsingException) {
            null
        }
        if (usages == null || SERVER_AUTH !in usages) return IdentityProblem.NOT_A_SERVER_CERTIFICATE
        val names = try {
            leaf.subjectAlternativeNames
        } catch (e: CertificateParsingException) {
            null
        }
        val addresses = names.orEmpty().filter { it.size >= 2 && it[0] == IP_ADDRESS_NAME }.mapNotNull { it[1] as? String }
        return if (addresses.any { Validation.ipv4(it) == host.hostAddress }) null else IdentityProblem.WRONG_ADDRESS
    }

    /** True when [leaf] has an extended key usage extension that does not allow serverAuth. */
    fun excludesServerAuth(leaf: X509Certificate): Boolean {
        val usages = try {
            leaf.extendedKeyUsage
        } catch (e: CertificateParsingException) {
            return false
        }
        return usages != null && SERVER_AUTH !in usages
    }
}

private fun Socket.closeQuietly() {
    try {
        close()
    } catch (_: IOException) {
    }
}

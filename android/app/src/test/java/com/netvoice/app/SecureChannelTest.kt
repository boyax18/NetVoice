package com.netvoice.app

import com.netvoice.app.net.CommunicationTrust
import com.netvoice.app.net.HandshakeInterruptedException
import com.netvoice.app.net.IdentityProblem
import com.netvoice.app.net.SecureChannel
import com.netvoice.app.net.SecureChannelException
import com.netvoice.app.net.SecureFailure
import com.netvoice.app.net.ServerIdentity
import com.netvoice.app.protocol.Framing
import org.json.JSONObject
import org.junit.AfterClass
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.BeforeClass
import org.junit.Test
import java.io.DataInputStream
import java.io.File
import java.io.IOException
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.KeyStore
import java.security.PrivateKey
import java.security.SecureRandom
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.util.Base64
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import javax.net.ssl.ExtendedSSLSession
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLException
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLServerSocket
import javax.net.ssl.SSLSocket

/**
 * The TLS client of the control channel against local TLS servers (protocol/README.md §2.1). Every key and
 * certificate is created for this run with the JDK's keytool in a temporary folder and deleted afterwards.
 */
class SecureChannelTest {
    /** Result of the server side of one connection. */
    private class ServerSide(val handshake: Boolean, val firstFrame: String?, val serverNames: Int)

    private fun loopback(): Inet4Address = InetAddress.getByName("127.0.0.1") as Inet4Address

    /** Starts a one-connection TLS server presenting [chain] and returns its port and outcome. */
    private fun tlsServer(
        chain: List<X509Certificate>,
        protocols: List<String>? = null,
        suites: List<String>? = null,
    ): Pair<Int, CompletableFuture<ServerSide>> {
        val store = KeyStore.getInstance("PKCS12").apply { load(null, null) }
        store.setKeyEntry("server", serverKey, PASSWORD, chain.toTypedArray())
        val kmf = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(store, PASSWORD) }
        val context = SSLContext.getInstance("TLS").apply { init(kmf.keyManagers, null, null) }
        val server = context.serverSocketFactory.createServerSocket(0, 1, loopback()) as SSLServerSocket
        protocols?.let { server.enabledProtocols = it.toTypedArray() }
        suites?.let { server.enabledCipherSuites = it.toTypedArray() }
        val outcome = CompletableFuture<ServerSide>()
        Thread {
            server.use {
                try {
                    (server.accept() as SSLSocket).use { s ->
                        s.soTimeout = 5000
                        val handshake = try {
                            s.startHandshake()
                            true
                        } catch (e: IOException) {
                            false
                        }
                        val names = if (handshake) (s.session as ExtendedSSLSession).requestedServerNames.size else -1
                        val frame = if (handshake) {
                            try {
                                Framing.read(DataInputStream(s.inputStream))
                            } catch (e: IOException) {
                                null
                            }
                        } else null
                        outcome.complete(ServerSide(handshake, frame, names))
                    }
                } catch (e: IOException) {
                    outcome.complete(ServerSide(false, null, -1))
                }
            }
        }.apply { isDaemon = true }.start()
        return server.localPort to outcome
    }

    private fun connect(port: Int, channel: SecureChannel = SecureChannel(listOf(ca)), timeoutMs: Int = 5000): SSLSocket {
        val raw = Socket()
        raw.connect(InetSocketAddress(loopback(), port), 5000)
        return channel.handshake(raw, loopback(), port, timeoutMs)
    }

    private fun expectFailure(port: Int, failure: SecureFailure, channel: SecureChannel = SecureChannel(listOf(ca))): SecureChannelException {
        try {
            connect(port, channel).close()
        } catch (e: SecureChannelException) {
            assertEquals(e.toString(), failure, e.failure)
            return e
        }
        fail("the handshake succeeded")
        throw AssertionError()
    }

    @Test(timeout = 20000)
    fun verifiedServerGetsTls13AndDataOnlyAfterTheHandshake() {
        val (port, server) = tlsServer(listOf(certificates.getValue("valid"), ca))
        connect(port).use { tls ->
            assertEquals("TLSv1.3", tls.session.protocol)
            assertTrue(tls.session.cipherSuite in SecureChannel.CIPHER_SUITES)
            tls.outputStream.write(Framing.encode("""{"type":"hello","protocol":2,"username":"Ana"}"""))
            tls.outputStream.flush()
            val side = server.get(10, TimeUnit.SECONDS)
            assertTrue(side.handshake)
            assertEquals("Ana", JSONObject(side.firstFrame!!).getString("username"))
            assertEquals("an IP address is never sent as SNI", 0, side.serverNames)
        }
    }

    @Test(timeout = 20000)
    fun tls12ServerNegotiatesAnEcdheAeadSuite() {
        // Android 8 and 9 (API 26–28) have TLS 1.2 only.
        val (port, _) = tlsServer(listOf(certificates.getValue("valid"), ca), protocols = listOf("TLSv1.2"),
            suites = listOf("TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256"))
        connect(port).use { tls ->
            assertEquals("TLSv1.2", tls.session.protocol)
            assertEquals("TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256", tls.session.cipherSuite)
        }
    }

    @Test(timeout = 20000)
    fun aServerOfferingOnlyANonAeadSuiteIsRefused() {
        // A downgrade attempt to CBC (or to any suite outside the allowed list) cannot complete.
        val (port, server) = tlsServer(listOf(certificates.getValue("valid"), ca), protocols = listOf("TLSv1.2"),
            suites = listOf("TLS_ECDHE_ECDSA_WITH_AES_128_CBC_SHA256"))
        expectFailure(port, SecureFailure.ENCRYPTION)
        assertTrue(!server.get(10, TimeUnit.SECONDS).handshake)
    }

    @Test(timeout = 60000)
    fun everyInvalidServerCertificateFailsTheIdentityCheck() {
        val cases = mapOf(
            "wrong-address" to IdentityProblem.WRONG_ADDRESS,
            "common-name-only" to IdentityProblem.WRONG_ADDRESS,
            "expired" to IdentityProblem.EXPIRED,
            "not-yet-valid" to IdentityProblem.NOT_YET_VALID,
            "leaf-is-ca" to IdentityProblem.NOT_A_SERVER_CERTIFICATE,
            "impersonator" to IdentityProblem.UNTRUSTED,
        )
        for ((name, problem) in cases) {
            val chain = if (name == "impersonator") listOf(certificates.getValue(name), otherCa)
            else listOf(certificates.getValue(name), ca)
            val (port, server) = tlsServer(chain)
            val error = expectFailure(port, SecureFailure.IDENTITY)
            assertEquals(name, problem, error.identity)
            val side = server.get(10, TimeUnit.SECONDS)
            assertTrue("$name: the client must abort inside the handshake", !side.handshake && side.firstFrame == null)
        }
    }

    @Test(timeout = 20000)
    fun aSelfSignedServerIsUntrusted() {
        val (port, _) = tlsServer(listOf(selfSigned))
        assertEquals(IdentityProblem.UNTRUSTED, expectFailure(port, SecureFailure.IDENTITY).identity)
    }

    @Test(timeout = 20000)
    fun aClientAuthOnlyCertificateIsNotAServerCertificate() {
        // V-04: the platform trust manager refuses this chain before the NetVoice checks; the reason is still named.
        val (port, server) = tlsServer(listOf(certificates.getValue("client-auth-only"), ca))
        assertEquals(IdentityProblem.NOT_A_SERVER_CERTIFICATE, expectFailure(port, SecureFailure.IDENTITY).identity)
        val side = server.get(10, TimeUnit.SECONDS)
        assertTrue("the client must abort inside the handshake", !side.handshake && side.firstFrame == null)
    }

    @Test
    fun onlyAnExtendedKeyUsageWithoutServerAuthIsReportedAsSuch() {
        assertTrue(ServerIdentity.excludesServerAuth(certificates.getValue("client-auth-only")))
        assertFalse(ServerIdentity.excludesServerAuth(certificates.getValue("valid")))
        assertFalse("no extension at all is left to the NetVoice checks", ServerIdentity.excludesServerAuth(ca))
    }

    @Test(timeout = 20000)
    fun aBuildWithoutTheCommunicationCaTrustsNothing() {
        val (port, _) = tlsServer(listOf(certificates.getValue("valid"), ca))
        val error = expectFailure(port, SecureFailure.IDENTITY, SecureChannel(emptyList()))
        assertEquals(IdentityProblem.NO_TRUST_ANCHOR, error.identity)
    }

    @Test(timeout = 20000)
    fun aPlaintextProtocol1ServerIsReportedAsIncompatible() {
        // Server 1.3.0 reads a 4-byte length, finds the ClientHello too large and answers in plaintext.
        ServerSocket(0, 1, loopback()).use { server ->
            Thread {
                try {
                    server.accept().use { s ->
                        s.soTimeout = 5000
                        val input = DataInputStream(s.getInputStream())
                        input.readInt()
                        s.getOutputStream().write(Framing.encode(
                            """{"type":"error","code":"frame_too_large","message":"too large","fatal":true}""", 65536))
                        s.getOutputStream().flush()
                        s.shutdownOutput() // FIN after the frame; draining below avoids a reset that could drop it
                        while (input.read(ByteArray(4096)) >= 0) Unit
                    }
                } catch (_: IOException) {
                }
            }.apply { isDaemon = true }.start()
            expectFailure(server.localPort, SecureFailure.INCOMPATIBLE)
        }
    }

    @Test(timeout = 20000)
    fun aSilentServerTimesOutAndAClosingServerInterruptsTheHandshake() {
        ServerSocket(0, 1, loopback()).use { server ->
            try {
                connect(server.localPort, timeoutMs = 500).close()
                fail("handshake with a silent server succeeded")
            } catch (e: SocketTimeoutException) {
                // expected
            }
        }
        ServerSocket(0, 1, loopback()).use { server ->
            Thread {
                try {
                    server.accept().close()
                } catch (_: IOException) {
                }
            }.apply { isDaemon = true }.start()
            try {
                connect(server.localPort).close()
                fail("handshake with a closing server succeeded")
            } catch (e: HandshakeInterruptedException) {
                // expected: a network failure, retried like one, never a downgrade
            }
        }
    }

    @Test
    fun androidHandshakeErrorsAreClassified() {
        // BoringSSL (Conscrypt) wording on Android, which the JVM tests cannot produce directly.
        val notTls = SSLException("Read error: ssl=0x7b: Failure in SSL library, usually a protocol error\n" +
            "error:100000f7:SSL routines:OPENSSL_internal:WRONG_VERSION_NUMBER (external/boringssl/src/ssl/tls_record.cc:242)")
        assertEquals(SecureFailure.INCOMPATIBLE, (SecureChannel.classify(notTls, null) as SecureChannelException).failure)
        // Conscrypt's engine socket (default on recent Android): observed on the API 37 emulator against server 1.3.0.
        val engineNotTls = SSLException("Unable to parse TLS packet header")
        assertEquals(SecureFailure.INCOMPATIBLE, (SecureChannel.classify(engineNotTls, null) as SecureChannelException).failure)
        val reset = SSLHandshakeException("Read error: ssl=0x7b: I/O error during system call, Connection reset by peer")
        assertTrue(SecureChannel.classify(reset, null) is HandshakeInterruptedException)
        val alert = SSLHandshakeException("Handshake failed: error:10000410:SSL routines:OPENSSL_internal:SSLV3_ALERT_HANDSHAKE_FAILURE")
        assertEquals(SecureFailure.ENCRYPTION, (SecureChannel.classify(alert, null) as SecureChannelException).failure)
        val timeout = SocketTimeoutException("Read timed out")
        assertTrue(SecureChannel.classify(SSLException("wrapped", timeout), null) === timeout)
        val identity = SecureChannel.classify(SSLHandshakeException("anything"), IdentityProblem.EXPIRED) as SecureChannelException
        assertEquals(SecureFailure.IDENTITY, identity.failure)
        assertEquals(IdentityProblem.EXPIRED, identity.identity)
    }

    @Test(timeout = 30000)
    fun aWithdrawnServerKeyIsRefusedForEveryCertificateIssuedForIt() {
        val withdrawn = setOf(CommunicationTrust.publicKeySha256(certificates.getValue("valid")))
        for (name in listOf("valid", "wrong-address")) { // two certificates for the same key
            val (port, server) = tlsServer(listOf(certificates.getValue(name), ca))
            val error = expectFailure(port, SecureFailure.IDENTITY, SecureChannel(listOf(ca), withdrawn))
            assertEquals(name, IdentityProblem.WITHDRAWN, error.identity)
            val side = server.get(10, TimeUnit.SECONDS)
            assertTrue("$name: the client must abort inside the handshake", !side.handshake && side.firstFrame == null)
        }
    }

    @Test(timeout = 30000)
    fun aWithdrawnCaIsNoLongerTrusted() {
        // Two CAs during a rotation; the second one's key is withdrawn.
        val channel = SecureChannel(listOf(ca, otherCa), setOf(CommunicationTrust.publicKeySha256(otherCa)))
        val (impostorPort, _) = tlsServer(listOf(certificates.getValue("impersonator"), otherCa))
        assertEquals(IdentityProblem.UNTRUSTED, expectFailure(impostorPort, SecureFailure.IDENTITY, channel).identity)
        val (port, _) = tlsServer(listOf(certificates.getValue("valid"), ca))
        connect(port, channel).use { tls -> assertTrue(tls.session.protocol in SecureChannel.PROTOCOLS) }
        // Withdrawing the only CA leaves nothing to trust.
        val (lastPort, _) = tlsServer(listOf(certificates.getValue("valid"), ca))
        val error = expectFailure(lastPort, SecureFailure.IDENTITY, SecureChannel(listOf(ca), setOf(CommunicationTrust.publicKeySha256(ca))))
        assertEquals(IdentityProblem.NO_TRUST_ANCHOR, error.identity)
    }

    @Test
    fun withdrawnKeysAreNamedByPublicKeyAndParsedStrictly() {
        val valid = CommunicationTrust.publicKeySha256(certificates.getValue("valid"))
        assertEquals(valid, CommunicationTrust.publicKeySha256(certificates.getValue("wrong-address")))
        assertTrue(valid != CommunicationTrust.publicKeySha256(ca))
        assertTrue(Regex("[0-9a-f]{64}").matches(valid))
        val other = CommunicationTrust.publicKeySha256(otherCa)
        assertEquals(setOf(valid, other), CommunicationTrust.parseWithdrawn(" $valid ;${other.uppercase()};;not-a-hash;${valid.dropLast(1)}"))
        assertEquals(emptySet<String>(), CommunicationTrust.parseWithdrawn(""))
    }

    @Test
    fun compiledTrustKeepsOnlyCaCertificates() {
        val field = listOf(ca, certificates.getValue("valid")).joinToString(";") { Base64.getEncoder().encodeToString(it.encoded) }
        assertEquals(listOf(ca), CommunicationTrust.parse(field))
        assertEquals(emptyList<X509Certificate>(), CommunicationTrust.parse(""))
        assertEquals(emptyList<X509Certificate>(), CommunicationTrust.parse("not base64!"))
        assertEquals(emptyList<X509Certificate>(), CommunicationTrust.parse(Base64.getEncoder().encodeToString(ByteArray(40))))
    }

    companion object {
        private val PASSWORD = Base64.getEncoder().encodeToString(ByteArray(18).also(SecureRandom()::nextBytes)).toCharArray()
        private lateinit var dir: File
        private lateinit var ca: X509Certificate
        private lateinit var otherCa: X509Certificate
        private lateinit var selfSigned: X509Certificate
        private lateinit var serverKey: PrivateKey
        private val certificates = mutableMapOf<String, X509Certificate>()

        private fun keytool(vararg args: String) {
            val exe = File(System.getProperty("java.home"), "bin/keytool" + if (File.separatorChar == '\\') ".exe" else "")
            val process = ProcessBuilder(listOf(exe.path, *args, "-storepass:env", "NV_TEST_PASS"))
                .directory(dir).redirectErrorStream(true)
                .apply { environment()["NV_TEST_PASS"] = String(PASSWORD) }
                .start()
            val output = process.inputStream.bufferedReader().readText()
            check(process.waitFor(60, TimeUnit.SECONDS) && process.exitValue() == 0) { "keytool ${args.first()}: $output" }
        }

        private fun load(name: String): X509Certificate =
            File(dir, name).inputStream().use { CertificateFactory.getInstance("X.509").generateCertificate(it) as X509Certificate }

        private fun newCa(alias: String, store: String, name: String) {
            keytool("-genkeypair", "-alias", alias, "-keyalg", "EC", "-groupname", "secp256r1", "-dname", "CN=$name",
                "-ext", "bc:c=ca:true,pathlen:0", "-ext", "ku:c=keyCertSign,cRLSign", "-validity", "30",
                "-storetype", "PKCS12", "-keystore", store)
            keytool("-exportcert", "-rfc", "-alias", alias, "-keystore", store, "-file", "$alias.pem")
        }

        private fun issue(name: String, store: String = "ca.p12", alias: String = "ca", vararg ext: String) {
            keytool("-gencert", "-alias", alias, "-keystore", store, "-infile", "server.csr", "-outfile", "$name.pem",
                "-rfc", *ext)
            certificates[name] = load("$name.pem")
        }

        @BeforeClass
        @JvmStatic
        fun createCertificates() {
            dir = File(System.getProperty("java.io.tmpdir"), "netvoice-tls-test-${System.nanoTime()}").apply { mkdirs() }
            newCa("ca", "ca.p12", "NetVoice Communication CA unit test (disposable)")
            newCa("other", "other.p12", "Impersonating CA unit test")
            ca = load("ca.pem")
            otherCa = load("other.pem")
            keytool("-genkeypair", "-alias", "server", "-keyalg", "EC", "-groupname", "secp256r1", "-dname", "CN=127.0.0.1",
                "-ext", "san=ip:127.0.0.1", "-ext", "eku=serverAuth", "-validity", "30",
                "-storetype", "PKCS12", "-keystore", "server.p12")
            keytool("-certreq", "-alias", "server", "-keystore", "server.p12", "-file", "server.csr")
            val serverStore = KeyStore.getInstance("PKCS12").apply { File(dir, "server.p12").inputStream().use { load(it, PASSWORD) } }
            serverKey = serverStore.getKey("server", PASSWORD) as PrivateKey
            selfSigned = serverStore.getCertificate("server") as X509Certificate

            val server = arrayOf("-ext", "eku=serverAuth")
            issue("valid", "ca.p12", "ca", "-ext", "san=ip:127.0.0.1", *server, "-validity", "30")
            issue("wrong-address", "ca.p12", "ca", "-ext", "san=ip:10.9.8.7", *server, "-validity", "30")
            issue("common-name-only", "ca.p12", "ca", *server, "-validity", "30")
            issue("expired", "ca.p12", "ca", "-ext", "san=ip:127.0.0.1", *server, "-startdate", "-20d", "-validity", "10")
            issue("not-yet-valid", "ca.p12", "ca", "-ext", "san=ip:127.0.0.1", *server, "-startdate", "+20d", "-validity", "10")
            issue("leaf-is-ca", "ca.p12", "ca", "-ext", "san=ip:127.0.0.1", *server, "-ext", "bc=ca:true", "-validity", "30")
            issue("client-auth-only", "ca.p12", "ca", "-ext", "san=ip:127.0.0.1", "-ext", "eku=clientAuth", "-validity", "30")
            issue("impersonator", "other.p12", "other", "-ext", "san=ip:127.0.0.1", *server, "-validity", "30")
        }

        @AfterClass
        @JvmStatic
        fun deleteCertificates() {
            dir.deleteRecursively()
        }
    }
}

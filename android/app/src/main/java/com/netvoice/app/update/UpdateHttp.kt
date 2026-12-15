package com.netvoice.app.update

import android.net.Network
import com.netvoice.app.BuildConfig
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.IOException
import java.io.InputStream
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLException

/** One HTTPS GET that does not follow redirects, so every hop can be checked against [UrlPolicy]. */
internal interface HttpTransport {
    @Throws(IOException::class)
    fun open(url: URL): HttpResponse
}

internal interface HttpResponse : Closeable {
    val code: Int
    val contentLength: Long
    val body: InputStream
    fun header(name: String): String?
}

/** A response body as fetched, with every approved URL visited on the way. */
internal class Fetched(val bytes: ByteArray, val hops: List<URL>)

internal class UpdateHttp(private val transport: HttpTransport, private val maxRedirects: Int = UpdateConfig.MAX_REDIRECTS) {
    /**
     * Follows redirects manually. Each hop must satisfy [UrlPolicy.isApprovedHop] (HTTPS on this repository's
     * GitHub release hosts) before any connection is made to it. [missing] is reported for HTTP 404/410.
     */
    fun openFollowing(start: URL, missing: FailureKind, hops: MutableList<URL>? = null): HttpResponse {
        var url = start
        for (attempt in 0..maxRedirects) {
            if (!UrlPolicy.isApprovedHop(url)) {
                throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "Blocked request to an unapproved location (${url.host})")
            }
            hops?.add(url)
            val response = try {
                transport.open(url)
            } catch (e: IOException) {
                throw classify(e)
            }
            when (response.code) {
                200 -> return response
                301, 302, 303, 307, 308 -> {
                    val next = UrlPolicy.resolve(url, response.header("Location"))
                    response.close()
                    url = next ?: throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "Redirect without a valid location")
                }
                else -> {
                    val failure = statusFailure(response, missing)
                    response.close()
                    throw failure
                }
            }
        }
        throw UpdateException(FailureKind.UNAPPROVED_SOURCE, "Too many redirects")
    }

    fun fetch(url: URL, maxBytes: Int, missing: FailureKind): Fetched {
        val hops = mutableListOf<URL>()
        openFollowing(url, missing, hops).use { response ->
            if (response.contentLength > maxBytes) throw UpdateException(FailureKind.TOO_LARGE, "Response too large")
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(8192)
            try {
                while (true) {
                    val n = response.body.read(buffer)
                    if (n < 0) break
                    if (out.size() + n > maxBytes) throw UpdateException(FailureKind.TOO_LARGE, "Response too large")
                    out.write(buffer, 0, n)
                }
            } catch (e: IOException) {
                throw classify(e)
            }
            return Fetched(out.toByteArray(), hops)
        }
    }

    companion object {
        fun classify(e: IOException): UpdateException = when (e) {
            is UnknownHostException, is ConnectException, is NoRouteToHostException ->
                UpdateException(FailureKind.NO_INTERNET, "Network unavailable: ${e.javaClass.simpleName}", e)
            is SocketTimeoutException -> UpdateException(FailureKind.TIMEOUT, "Request timed out", e)
            is SSLException -> UpdateException(FailureKind.SECURE_CONNECTION, "TLS failure: ${e.javaClass.simpleName}", e)
            else -> UpdateException(FailureKind.NO_INTERNET, "Connection interrupted: ${e.javaClass.simpleName}", e)
        }

        fun statusFailure(response: HttpResponse, missing: FailureKind): UpdateException {
            val code = response.code
            val retryAfter = response.header("Retry-After")?.trim()?.toLongOrNull()
            return when {
                code == 404 || code == 410 -> UpdateException(missing, "HTTP $code")
                code == 429 || (code == 403 && (response.header("X-RateLimit-Remaining") == "0" || retryAfter != null)) ->
                    UpdateException(FailureKind.RATE_LIMITED, "HTTP $code (rate limited)", retryAfterSeconds = retryAfter)
                code in 500..599 -> UpdateException(FailureKind.SERVER_ERROR, "HTTP $code")
                else -> UpdateException(FailureKind.HTTP_ERROR, "HTTP $code")
            }
        }
    }
}

/**
 * Platform HTTPS with the system trust store and normal hostname verification. When [network] is given the
 * request is bound to it (a validated internet network chosen by the caller); otherwise the default network is
 * used. The LAN voice sockets are bound to Wi-Fi separately and are never used here.
 */
internal class UrlConnectionTransport(private val network: Network?) : HttpTransport {
    override fun open(url: URL): HttpResponse {
        val connection = (network?.openConnection(url) ?: url.openConnection()) as? HttpsURLConnection
            ?: throw IOException("Only HTTPS is allowed")
        connection.instanceFollowRedirects = false
        connection.connectTimeout = UpdateConfig.CONNECT_TIMEOUT_MS
        connection.readTimeout = UpdateConfig.READ_TIMEOUT_MS
        connection.useCaches = false
        connection.setRequestProperty("User-Agent", "NetVoice-Updater/${BuildConfig.VERSION_NAME} (Android)")
        connection.setRequestProperty("Accept-Encoding", "identity")
        val code = try {
            connection.responseCode
        } catch (e: IOException) {
            connection.disconnect()
            throw e
        }
        return object : HttpResponse {
            override val code = code
            override val contentLength: Long = connection.contentLengthLong
            override val body: InputStream by lazy { connection.inputStream }
            override fun header(name: String): String? = connection.getHeaderField(name)
            override fun close() = connection.disconnect()
        }
    }
}

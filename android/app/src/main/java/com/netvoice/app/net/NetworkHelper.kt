package com.netvoice.app.net

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Handler
import java.net.Inet4Address
import java.net.InetAddress
import java.nio.ByteBuffer

internal object NetworkHelper {
    /** One passive observer for the process-wide client, delivered on its controller thread. */
    fun observe(context: Context, handler: Handler, changed: (Network, Set<WifiAddress>) -> Unit): (() -> Unit)? {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return null
        val request = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
            .build()
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onLinkPropertiesChanged(network: Network, properties: LinkProperties) {
                val addresses = properties.linkAddresses.mapNotNull { link ->
                    (link.address as? Inet4Address)?.let { WifiAddress(it, link.prefixLength) }
                }
                changed(network, addresses.toSet())
            }

            override fun onLost(network: Network) = changed(network, emptySet())
        }
        cm.registerNetworkCallback(request, callback, handler)
        return { cm.unregisterNetworkCallback(callback) }
    }
}

internal data class WifiAddress(val address: Inet4Address, val prefixLength: Int) {
    val usable: Boolean
        get() = !address.isAnyLocalAddress && !address.isLoopbackAddress &&
            !address.isLinkLocalAddress && !address.isMulticastAddress

    fun matches(host: Inet4Address): Boolean {
        val difference = ByteBuffer.wrap(address.address).int xor ByteBuffer.wrap(host.address).int
        return prefixLength == 0 || difference ushr (32 - prefixLength) == 0
    }
}

internal data class WifiLink<T>(val network: T, val addresses: Set<WifiAddress>)

/** Selects only Wi-Fi links reported by the observer. A connection keeps its snapshot until it changes. */
internal class WifiSelection<T> {
    private val links = linkedMapOf<T, WifiLink<T>>()

    fun update(network: T, addresses: Set<WifiAddress>) {
        val usable = addresses.filterTo(linkedSetOf()) { it.usable }
        if (usable.isEmpty()) links.remove(network) else links[network] = WifiLink(network, usable)
    }

    fun isCurrent(link: WifiLink<T>): Boolean = links[link.network] == link

    fun clear() = links.clear()

    // Prefer a directly attached subnet when several Wi-Fi links are available. Otherwise allow routing.
    fun select(host: Inet4Address?): WifiLink<T>? = links.values.maxByOrNull { link ->
        link.addresses.filter { host != null && it.matches(host) }.maxOfOrNull { it.prefixLength } ?: -1
    }
}

/** The caller has already validated the dotted-quad literal. */
internal fun numericIpv4(host: String): Inet4Address =
    InetAddress.getByAddress(host.split('.').map { it.toInt().toByte() }.toByteArray()) as Inet4Address

package com.netvoice.app.net

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import java.net.Inet4Address

/**
 * Finds the Wi-Fi network so sockets can be bound to it explicitly. Binding keeps NetVoice traffic on
 * Wi-Fi even when Android marks the Wi-Fi as having no internet and prefers mobile data as the default.
 */
object NetworkHelper {
    data class WifiStatus(val network: Network?, val address: String?)

    @Suppress("DEPRECATION") // allNetworks is the simplest synchronous query; still supported.
    fun wifi(context: Context): WifiStatus {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return WifiStatus(null, null)
        for (network in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(network) ?: continue
            if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue
            val address = cm.getLinkProperties(network)?.linkAddresses
                ?.map { it.address }
                ?.firstOrNull { it is Inet4Address && !it.isLoopbackAddress }
                ?.hostAddress
            return WifiStatus(network, address)
        }
        return WifiStatus(null, null)
    }
}

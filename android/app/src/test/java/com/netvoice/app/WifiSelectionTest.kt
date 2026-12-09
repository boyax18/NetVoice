package com.netvoice.app

import com.netvoice.app.net.WifiAddress
import com.netvoice.app.net.WifiSelection
import com.netvoice.app.net.numericIpv4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WifiSelectionTest {
    @Test
    fun waitsForUsableWifiIpv4() {
        val wifi = WifiSelection<String>()
        val server = numericIpv4("192.0.2.5")
        assertNull(wifi.select(server))
        wifi.update("local", setOf(address("169.254.0.1"), address("127.0.0.1"), address("0.0.0.0")))
        assertNull(wifi.select(server))
        wifi.update("local", setOf(address("192.0.2.20")))
        assertEquals("local", wifi.select(server)?.network)
    }

    @Test
    fun prefersMostSpecificLocalWifiButAllowsARoutedDestination() {
        val wifi = WifiSelection<String>()
        wifi.update("first", setOf(address("192.0.0.2", 16)))
        wifi.update("second", setOf(address("192.0.2.2")))
        assertEquals("second", wifi.select(numericIpv4("192.0.2.5"))?.network)
        assertEquals("first", wifi.select(numericIpv4("198.51.100.5"))?.network)
    }

    @Test
    fun otherWifiAppearingDoesNotInvalidateTheConnectionSnapshot() {
        val wifi = WifiSelection<String>()
        wifi.update("first", setOf(address("192.0.2.10")))
        val selected = requireNotNull(wifi.select(numericIpv4("198.51.100.5")))
        wifi.update("second", setOf(address("198.51.100.10")))
        assertTrue(wifi.isCurrent(selected))
        wifi.update("second", emptySet())
        assertTrue(wifi.isCurrent(selected))
    }

    @Test
    fun changingIpv4OrLosingTheSelectedWifiInvalidatesItsSnapshot() {
        val wifi = WifiSelection<String>()
        val server = numericIpv4("192.0.2.5")
        wifi.update("first", setOf(address("192.0.2.10")))
        val original = requireNotNull(wifi.select(server))
        wifi.update("first", setOf(address("192.0.2.11")))
        assertFalse(wifi.isCurrent(original))
        val renewed = requireNotNull(wifi.select(server))
        wifi.update("second", setOf(address("192.0.2.12")))
        wifi.update("first", emptySet())
        assertFalse(wifi.isCurrent(renewed))
        assertEquals("second", wifi.select(server)?.network)
        wifi.update("second", emptySet())
        assertNull(wifi.select(server))
    }

    private fun address(host: String, prefixLength: Int = 24) = WifiAddress(numericIpv4(host), prefixLength)
}

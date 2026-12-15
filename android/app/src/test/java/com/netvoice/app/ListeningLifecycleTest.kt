package com.netvoice.app

import org.junit.Assert.*
import org.junit.Test
import java.io.File

class ListeningLifecycleTest {
    @Test
    fun backgroundOnlyKeepsConnectionWithAServiceRequest() {
        assertFalse(UiState().backgroundListening)
        assertFalse(shouldKeepConnection(activityVisible = false, serviceRequested = false))
        assertTrue(shouldKeepConnection(activityVisible = true, serviceRequested = false))
        assertTrue(shouldKeepConnection(activityVisible = false, serviceRequested = true))
    }

    /** Regression: Home, recent-app dismissal and screen lock must keep a Background Listening connection. */
    @Test
    fun leavingTheAppKeepsTheConnectionOnlyWhileBackgroundListeningOwnsIt() {
        // A reinstall (for example 1.3.0 -> 1.4.0, required by the signing-key change) clears the saved
        // preference, so the state starts OFF and leaving the app disconnects until the user turns it on again.
        val reinstalled = UiState()
        assertFalse(reinstalled.backgroundListening)
        // Activity stopped (Home, recents swipe, screen lock): only a listening service keeps the user online.
        assertFalse(shouldKeepConnection(activityVisible = false, serviceRequested = reinstalled.backgroundListening))
        assertTrue(shouldKeepConnection(activityVisible = false, serviceRequested = true))
    }

    /** Regression: the CPU must stay awake for heartbeats while the listening service owns the connection. */
    @Test
    fun listeningCpuHoldIsAcquiredOnceAndReleasedOnce() {
        var acquired = 0
        var released = 0
        val cpu = ListeningCpuHold(acquire = { acquired++ }, release = { released++ })
        cpu.drop()
        assertEquals(0, released)
        cpu.hold()
        cpu.hold()
        assertTrue(cpu.held)
        assertEquals(1, acquired)
        cpu.drop() // stopActive (manual disconnect, lost connection, switch turned off)
        cpu.drop() // the following onDestroy
        assertFalse(cpu.held)
        assertEquals(1, released)
        cpu.hold() // a later listening session
        assertEquals(2, acquired)
    }

    /** Regression: the service must survive task removal and be allowed to hold the CPU. */
    @Test
    fun manifestKeepsTheListeningServiceAcrossTaskRemoval() {
        val manifest = File("src/main/AndroidManifest.xml").readText()
        assertTrue(manifest.contains("android.permission.WAKE_LOCK"))
        val service = Regex("<service[^>]*\\.NetVoiceService\"[^>]*/>").find(manifest)?.value
        assertNotNull(service)
        assertTrue(service!!.contains("android:foregroundServiceType=\"mediaPlayback\""))
        assertFalse("recent-app dismissal must not stop Background Listening", service.contains("stopWithTask"))
        assertFalse(manifest.contains("excludeFromRecents"))
    }

    @Test
    fun oneServiceOwnsTheConnectionAcrossReopenAndReconnect() {
        val lifecycle = ListeningLifecycle()
        assertTrue(lifecycle.request("first"))
        assertFalse(lifecycle.request("duplicate"))
        assertTrue(lifecycle.promote("first"))
        assertFalse(lifecycle.expireStart("first"))
        assertFalse(lifecycle.release("duplicate"))
        assertEquals("first", lifecycle.token)
        assertTrue(lifecycle.release("first"))
        assertTrue(lifecycle.request("new connection"))
        assertFalse(lifecycle.release("first"))
        assertTrue(lifecycle.expireStart("new connection"))
        assertFalse(lifecycle.promote("new connection"))
        assertNull(lifecycle.token)
    }

    @Test
    fun delayedGrantCanOnlyStartCaptureInTheResumedActivity() {
        val mic = PttForeground()
        val first = Any()
        val second = Any()
        var captures = 0
        assertFalse(mic.startCapture { captures++ })
        mic.resume(first)
        mic.resume(second)
        assertFalse(mic.pause(first))
        assertTrue(mic.startCapture { captures++ })
        assertTrue(mic.pause(second))
        assertFalse(mic.startCapture { captures++ })
        assertEquals(1, captures)
    }

    @Test
    fun inviteNotificationsDeduplicateAndActionsExpireWithConnectionOrInvitation() {
        val invite = Invitation(5, true, 2, "Ana", 30000, deadlineMs = 2000)
        val connected = UiState(link = Link.CONNECTED, invitation = invite, connectionGeneration = 3)
        val key = InvitationKey(3, 5)
        assertEquals(ListeningInvitation(key, "Ana", 2000), ListeningInvitation.from(connected, 1990))
        assertEquals(ListeningInvitation.from(connected, 1990),
            ListeningInvitation.from(connected.copy(muted = true), 1999))
        assertTrue(InvitationAction.DECLINE.matches(connected, key, 1999))
        assertFalse(InvitationAction.ACCEPT.matches(connected, key, 2000))
        assertFalse(InvitationAction.ACCEPT.matches(connected, key.copy(generation = 2), 1999))
        assertFalse(InvitationAction.DECLINE.matches(connected, key.copy(id = 4), 1999))
        assertFalse(InvitationAction.CANCEL.matches(connected, key, 1999))
        assertNull(ListeningInvitation.from(connected.copy(link = Link.RECONNECTING), 1999))
        assertNull(ListeningInvitation.from(connected.copy(invitation = invite.copy(waiting = true)), 1999))
        assertNull(ListeningInvitation.from(connected.copy(invitation = null), 1999))
    }
}

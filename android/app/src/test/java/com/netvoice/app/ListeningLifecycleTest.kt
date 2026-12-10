package com.netvoice.app

import org.junit.Assert.*
import org.junit.Test

class ListeningLifecycleTest {
    @Test
    fun backgroundOnlyKeepsConnectionWithAServiceRequest() {
        assertFalse(UiState().backgroundListening)
        assertFalse(shouldKeepConnection(activityVisible = false, serviceRequested = false))
        assertTrue(shouldKeepConnection(activityVisible = true, serviceRequested = false))
        assertTrue(shouldKeepConnection(activityVisible = false, serviceRequested = true))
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

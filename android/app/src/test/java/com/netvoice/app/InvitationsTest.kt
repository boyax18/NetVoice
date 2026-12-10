package com.netvoice.app

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Client-side handling of the `invite` / `invite_closed` messages (protocol/README.md §4.3). */
class InvitationsTest {
    private fun invite(direction: String) = JSONObject()
        .put("type", "invite").put("invite_id", 7).put("direction", direction)
        .put("peer_id", 3).put("peer_name", "Ana").put("timeout_ms", 30000)

    @Test
    fun parsesIncomingAndOutgoingInvitations() {
        assertEquals(Invitation(7, true, 3, "Ana", 30000), Invitations.parse(invite("incoming")))
        assertEquals(Invitation(7, false, 3, "Ana", 30000), Invitations.parse(invite("outgoing")))
        assertEquals(30000L, Invitations.parse(invite("incoming").apply { remove("timeout_ms") })?.timeoutMs)
    }

    @Test
    fun rejectsMalformedInvitations() {
        assertNull(Invitations.parse(invite("sideways")))
        assertNull(Invitations.parse(invite("incoming").apply { remove("invite_id") }))
        assertNull(Invitations.parse(invite("incoming").apply { remove("peer_name") }))
        assertNull(Invitations.parse(invite("incoming").put("type", "session")))
    }

    @Test
    fun acceptedInvitationWaitsForTheFloorAndOnlyTheCallerCanCancel() {
        val parsed = Invitations.parse(invite("outgoing").put("type", "invite_waiting").put("timeout_ms", 60000))!!
        val state = UiState(link = Link.CONNECTED, connectionGeneration = 3, invitation = parsed)
        val key = InvitationKey(3, 7)
        assertTrue(parsed.waiting)
        assertEquals(60000L, parsed.timeoutMs)
        assertTrue(InvitationAction.CANCEL.matches(state, key, 100))
        assertNull(ListeningInvitation.from(state.copy(invitation = parsed.copy(incoming = true)), 100))
    }

    @Test
    fun closedNoticesNameTheOtherUserOnlyWhenTheyCausedIt() {
        assertNull(Invitations.closedNotice("accepted", incoming = true, peerName = "Ana"))
        assertNull(Invitations.closedNotice("accepted", incoming = false, peerName = "Ana"))
        assertNull(Invitations.closedNotice("declined", incoming = true, peerName = "Ana")) // I declined
        assertEquals("Ana declined the private call.", Invitations.closedNotice("declined", false, "Ana"))
        assertNull(Invitations.closedNotice("cancelled", incoming = false, peerName = "Ana")) // I cancelled
        assertEquals("Ana cancelled the private call invitation.", Invitations.closedNotice("cancelled", true, "Ana"))
        assertEquals("You missed a private call invitation from Ana.", Invitations.closedNotice("expired", true, "Ana"))
        assertEquals("Ana did not answer the private call invitation.", Invitations.closedNotice("expired", false, "Ana"))
        assertEquals("Ana disconnected. The private call invitation was closed.",
            Invitations.closedNotice("disconnected", true, "Ana"))
    }
}

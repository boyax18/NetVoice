"""Real-socket tests: a NetVoiceServer on 127.0.0.1 driven by simulated clients. Evidence label: [auto].

Every connection is TLS (protocol 2) verified against a disposable test CA, and every datagram is AES-256-GCM.
"""

import socket
import struct
import time
import unittest

import support
from netvoice.protocol import PROTOCOL_VERSION, PT_AUDIO, encode_audio_inner, encode_frame
from netvoice.simclient import SimClient, tone_frames


class IntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = support.ServerThread(max_talk_ms=60000)
        self.server.__enter__()
        self.clients: list[SimClient] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.close(graceful=False)
        self.server.stop()

    def client(self, name: str | None = None, udp: bool = True,
               *, source_host: str | None = None) -> SimClient:
        c = self.server.client(source_host=source_host)
        self.clients.append(c)
        if name is not None:
            reply = c.hello(name)
            self.assertEqual(reply["type"], "welcome", reply)
            if udp:
                self.assertTrue(c.register_udp())
        return c

    # NET-01 ---------------------------------------------------------------
    def test_handshake_partial_writes_and_roster(self) -> None:
        a = self.client()
        frame = encode_frame({"type": "hello", "protocol": PROTOCOL_VERSION, "username": "Ana"})
        for byte in frame:  # one byte per TLS record, each in its own TCP write
            a.send_raw(bytes([byte]))
            time.sleep(0.002)
        welcome = a.expect("welcome")
        self.assertEqual(welcome["udp_port"], self.server.server.udp_port)
        self.assertEqual(welcome["protocol"], PROTOCOL_VERSION)
        a.welcome = welcome
        b = self.client("Ben", udp=False)
        roster = a.latest("roster")
        self.assertEqual(sorted(u["name"] for u in roster["users"]), ["Ana", "Ben"])
        a.send({"type": "ping", "t": 5})
        self.assertEqual(a.expect("pong")["t"], 5)
        b.close()
        roster = a.latest("roster")
        self.assertEqual([u["name"] for u in roster["users"]], ["Ana"])

    def test_oversize_frame_closes_connection(self) -> None:
        a = self.client("Ana", udp=False)
        a.send_raw(struct.pack(">I", 9000) + b"x" * 10)
        error = a.expect("error")
        self.assertEqual((error["code"], error["fatal"]), ("frame_too_large", True))
        self.assertTrue(a.closed.wait(2))

    def test_invalid_json_is_nonfatal(self) -> None:
        a = self.client("Ana", udp=False)
        body = b"{not json"
        a.send_raw(struct.pack(">I", len(body)) + body)
        self.assertEqual(a.expect("error")["code"], "invalid_message")
        a.send({"type": "ping", "t": 1})
        self.assertEqual(a.expect("pong")["t"], 1)

    def test_duplicate_username_and_resume(self) -> None:
        a = self.client("Ana", udp=False)
        dup = self.client()
        self.assertEqual(dup.hello("ANA")["code"], "username_taken")
        self.assertTrue(dup.closed.wait(2))
        resumed = self.client()
        reply = resumed.hello("Ana", resume_token=a.welcome["session_token"])
        self.assertEqual(reply["type"], "welcome")
        self.assertEqual(a.expect("bye")["reason"], "replaced")
        self.assertTrue(a.closed.wait(2))

    def test_hello_required(self) -> None:
        a = self.client()
        a.send({"type": "ping", "t": 1})
        self.assertEqual(a.expect("error")["code"], "hello_required")
        self.assertTrue(a.closed.wait(2))

    def test_abrupt_disconnect_cleans_up(self) -> None:
        a = self.client("Ana")
        b = self.client("Ben")
        a.join(1)
        b.join(1)
        self.assertEqual(a.request_talk(1)["type"], "talk_granted")
        a.sock.shutdown(socket.SHUT_RDWR)  # no TLS close_notify, no bye: the network just goes away
        a.sock.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self.server.call(lambda: len(self.server.server.hub.clients)) == 1:
                break
            time.sleep(0.05)
        self.assertEqual(self.server.call(lambda: self.server.server.hub.sessions[1].speaker), None)
        b.clear()
        self.assertEqual(b.request_talk(1)["type"], "talk_granted")

    # NET-03 / SES ----------------------------------------------------------
    def test_shared_nat_address_keeps_udp_endpoints_distinct(self) -> None:
        a, b, listener = [self.client(name, source_host="127.0.0.1") for name in ("Ana", "Ben", "Cy")]
        endpoints = self.server.call(lambda: [c.udp_addr for c in self.server.server.hub.clients.values()])
        self.assertEqual({endpoint[0] for endpoint in endpoints}, {"127.0.0.1"})
        self.assertEqual(len({endpoint[1] for endpoint in endpoints}), 3)
        for client in (a, b, listener):
            client.join(1)
        grant = a.request_talk(1)
        b.send_audio(1, grant["burst_id"], 0, client_id=a.client_id)
        self.assertIsNone(listener.recv_audio(0.2))
        a.send_audio(1, grant["burst_id"], 0)
        for client in (b, listener):
            packet = client.recv_audio()
            self.assertIsNotNone(packet)
            self.assertEqual(packet.client_id, a.client_id)
        self.assertEqual(self.server.stats["audio_drop_wrong_sender"], 1)  # Ben's key cannot speak for Ana

    def test_distinct_ipv4_sources_exchange_group_audio(self) -> None:
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.2", 0))
            except OSError as exc:
                self.skipTest(f"loopback alias unavailable: {exc}")
        a = self.client("Ana", source_host="127.0.0.1")
        b = self.client("Ben", source_host="127.0.0.2")
        endpoints = self.server.call(lambda: [c.udp_addr for c in self.server.server.hub.clients.values()])
        self.assertEqual({endpoint[0] for endpoint in endpoints}, {"127.0.0.1", "127.0.0.2"})
        for speaker, listener in ((a, b), (b, a)):
            speaker.join(1)
            listener.join(1)
            grant = speaker.request_talk(1)
            self.assertEqual(grant["type"], "talk_granted")
            speaker.send_audio(1, grant["burst_id"], 0)
            packet = listener.recv_audio()
            self.assertIsNotNone(packet)
            self.assertEqual(packet.client_id, speaker.client_id)
            listener.expect("session", lambda m: m["session"]["speaker_id"] == speaker.client_id)
            listener.clear()
            speaker.send({"type": "talk_release", "session_id": 1, "burst_id": grant["burst_id"]})
            listener.expect("session", lambda m: m["session"]["speaker_id"] is None)

    def test_group_audio_reaches_all_listeners_only(self) -> None:
        a, b, c, d = (self.client(n) for n in ("Ana", "Ben", "Cy", "Dee"))
        for x in (a, b, c):
            x.join(1)
        d.join(2)
        frames = tone_frames(0.4)
        grant = a.talk(1, frames)
        self.assertEqual(grant["type"], "talk_granted")
        for listener in (b, c):
            got = listener.collect_audio(0.6)
            self.assertEqual([p.sequence for p, _ in got], list(range(len(frames))))
            self.assertTrue(all(p.client_id == a.client_id and p.burst_id == grant["burst_id"] for p, _ in got))
            self.assertEqual(got[3][0].payload, frames[3])
        self.assertIsNone(a.recv_audio(0.2))
        self.assertIsNone(d.recv_audio(0.2))

    def test_online_lobby_client_can_take_an_immediate_private_call(self) -> None:
        a = self.client("Ana")
        b = self.client("Ben", udp=False)
        a.join(1)
        roster = a.expect("roster", lambda m: any(u["id"] == b.client_id for u in m["users"]))
        self.assertIsNone(next(u for u in roster["users"] if u["id"] == b.client_id)["session_id"])
        b.send({"type": "ping", "t": 7})
        self.assertEqual(b.expect("pong")["t"], 7)
        self.assertTrue(b.register_udp())
        a.send({"type": "call", "user_id": b.client_id})
        direct = a.expect("session", lambda m: m["reason"] == "call")["session"]
        self.assertEqual(b.expect("session", lambda m: m["reason"] == "call")["session"], direct)
        self.assertFalse(a.has("invite"))
        self.assertFalse(b.has("invite"))
        grant = a.request_talk(direct["id"])
        self.assertEqual(grant["type"], "talk_granted")
        a.send_audio(direct["id"], grant["burst_id"], 0)
        packet = b.recv_audio()
        self.assertIsNotNone(packet)
        self.assertEqual(packet.client_id, a.client_id)
        a.send({"type": "talk_release", "session_id": direct["id"], "burst_id": grant["burst_id"]})
        a.send({"type": "leave"})
        self.assertEqual(a.expect("session", lambda m: m["reason"] == "call_ended")["session"]["id"], 1)
        self.assertIsNone(b.expect("session", lambda m: m["reason"] == "call_ended")["session"])
        b.send({"type": "ping", "t": 8})
        self.assertEqual(b.expect("pong")["t"], 8)

    def test_recalling_receiver_after_leaving_channel_opens_call_without_invitation(self) -> None:
        a, b, c = (self.client(name) for name in ("Ana", "Ben", "Cy"))
        b.join(1)
        a.send({"type": "call", "user_id": b.client_id})
        invite = b.expect("invite", lambda message: message["direction"] == "incoming")
        a.expect("invite", lambda message: message["invite_id"] == invite["invite_id"])
        b.send({"type": "leave"})
        for client in (a, b):
            closed = client.expect("invite_closed", lambda message: message["invite_id"] == invite["invite_id"])
            self.assertEqual(closed["reason"], "callee_idle")
        self.assertIsNone(b.expect("session", lambda message: message["reason"] == "left")["session"])
        a.send({"type": "call", "user_id": b.client_id})
        direct = a.expect("session", lambda message: message["reason"] == "call")["session"]
        self.assertEqual(b.expect("session", lambda message: message["reason"] == "call")["session"], direct)
        self.assertFalse(a.has("invite"))
        self.assertFalse(b.has("invite"))

        c.send({"type": "call", "user_id": b.client_id})
        incoming = b.expect("invite", lambda m: m["peer_id"] == c.client_id)
        c.expect("invite", lambda m: m["invite_id"] == incoming["invite_id"])
        b.close()
        self.assertEqual(c.expect("invite_closed")["reason"], "disconnected")
        self.assertIsNone(a.expect("session", lambda message: message["reason"] == "call_ended")["session"])
        c.send({"type": "call", "user_id": b.client_id})
        self.assertEqual(c.expect("error")["code"], "unknown_user")
        self.assertFalse(c.has("invite"))

    def test_private_switch_waits_for_transmission_and_isolates_udp(self) -> None:
        a, b, c = (self.client(name) for name in ("Ana", "Ben", "Cy"))
        b.join(1)
        a.send({"type": "call", "user_id": b.client_id})
        invitation = b.expect("invite")
        b.send({"type": "call_accept", "invite_id": invitation["invite_id"]})
        sid = a.expect("session", lambda m: m["reason"] == "call")["session"]["id"]
        self.assertEqual(b.expect("session", lambda m: m["reason"] == "call")["session"]["id"], sid)
        burst = b.request_talk(sid)["burst_id"]
        c.send({"type": "call", "user_id": b.client_id})
        invitation = b.expect("invite")
        b.send({"type": "call_accept", "invite_id": invitation["invite_id"]})
        c.expect("invite_waiting")
        b.send_audio(sid, burst, 0)
        self.assertEqual(a.recv_audio().session_id, sid)
        self.assertIsNone(c.recv_audio(0.1))
        b.send({"type": "talk_release", "session_id": sid, "burst_id": burst})
        self.assertIsNone(a.expect("session", lambda m: m["reason"] == "call_ended")["session"])
        new_sid = c.expect("session", lambda m: m["reason"] == "call")["session"]["id"]
        b.send_audio(sid, burst, 1)
        self.assertIsNone(c.recv_audio(0.1))
        new_burst = b.request_talk(new_sid)["burst_id"]
        b.send_audio(new_sid, new_burst, 0)
        self.assertEqual(c.recv_audio().session_id, new_sid)
        self.assertIsNone(a.recv_audio(0.1))
        b.send({"type": "talk_release", "session_id": new_sid, "burst_id": new_burst})
        b.send({"type": "leave"})
        self.assertEqual(b.expect("session", lambda m: m["reason"] == "call_ended")["session"]["id"], 1)

    def test_direct_audio_isolated_from_group(self) -> None:
        a, b, c = (self.client(n) for n in ("Ana", "Ben", "Cy"))
        for x in (a, b, c):
            x.join(1)
        a.send({"type": "call", "user_id": b.client_id})
        invite = b.expect("invite", lambda m: m["direction"] == "incoming")
        self.assertEqual((invite["peer_id"], invite["timeout_ms"]), (a.client_id, 30000))
        a.expect("invite", lambda m: m["direction"] == "outgoing")
        # until Ben accepts, both still hear General
        grant = c.talk(1, tone_frames(0.1))
        self.assertEqual(grant["type"], "talk_granted")
        self.assertEqual(len(a.collect_audio(0.4)), 5)
        self.assertEqual(len(b.collect_audio(0.4)), 5)
        b.send({"type": "call_accept", "invite_id": invite["invite_id"]})
        a.expect("invite_closed", lambda m: m["reason"] == "accepted")
        session = a.expect("session", lambda m: m["reason"] == "call")["session"]
        b.expect("session", lambda m: m["reason"] == "call")
        grant = a.talk(session["id"], tone_frames(0.2))
        self.assertEqual(grant["type"], "talk_granted")
        self.assertEqual(len(b.collect_audio(0.5)), 10)
        self.assertIsNone(c.recv_audio(0.2))
        # ending the call returns both to General
        b.send({"type": "leave"})
        for x in (a, b):
            back = x.expect("session", lambda m: m["reason"] == "call_ended")["session"]
            self.assertEqual(back["id"], 1)

    def test_contention_only_one_speaker(self) -> None:
        clients = [self.client(f"U{i}") for i in range(5)]
        for x in clients:
            x.join(1)
        for x in clients:
            x.send({"type": "talk_request", "session_id": 1})
        granted, denied = 0, 0
        for x in clients:
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if x.has("talk_granted"):
                    granted += 1
                    break
                if x.has("talk_denied"):
                    denied += 1
                    break
                time.sleep(0.01)
        self.assertEqual((granted, denied), (1, 4))

    def test_spoofed_and_invalid_datagrams_rejected(self) -> None:
        a, b = self.client("Ana"), self.client("Ben")
        a.join(1)
        b.join(1)
        burst = a.request_talk(1)["burst_id"]
        # Ana's key id and packet numbers are visible on the network; her key is not.
        genuine = a.seal(PT_AUDIO, encode_audio_inner(a.client_id, 1, burst, 0, bytes(640)))
        forged = bytearray(genuine)
        forged[-1] ^= 0x01
        spoofer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            spoofer.sendto(bytes(forged), a.udp_address)  # guessed tag
            spoofer.sendto(b"\x00" * 30, a.udp_address)
            spoofer.sendto(b"NV" + b"\x00" * 2000, a.udp_address)
            spoofer.sendto(genuine, a.udp_address)  # an intercepted datagram re-sent from another address
        finally:
            spoofer.close()
        a.sendto(genuine)  # the original arrives late: already seen
        b.send_audio(1, burst, 1, client_id=a.client_id)  # Ben's own key, Ana's identity
        self.assertIsNone(b.recv_audio(0.3))
        stats = self.server.stats
        self.assertEqual(stats.get("udp_auth_failed"), 1)
        self.assertEqual(stats.get("udp_invalid_bad_magic"), 1)
        self.assertEqual(stats.get("udp_invalid_bad_version"), 1)
        self.assertEqual(stats.get("audio_drop_unregistered"), 1)
        self.assertEqual(stats.get("udp_replay"), 1)
        self.assertEqual(stats.get("audio_drop_wrong_sender"), 1)
        self.assertNotIn("audio_forwarded", stats)
        a.send_audio(1, burst, 2)
        self.assertEqual(b.recv_audio().sequence, 2)

    def test_server_shutdown_sends_bye(self) -> None:
        a = self.client("Ana", udp=False)
        self.server.stop()
        self.assertEqual(a.expect("bye")["reason"], "shutdown")
        self.assertTrue(a.closed.wait(2))


if __name__ == "__main__":
    unittest.main()

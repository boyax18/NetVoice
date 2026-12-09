"""Real-socket tests: a NetVoiceServer on 127.0.0.1 driven by simulated clients. Evidence label: [auto]."""

import socket
import struct
import time
import unittest

import support
from netvoice.protocol import encode_frame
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

    def client(self, name: str | None = None, udp: bool = True) -> SimClient:
        c = SimClient("127.0.0.1", self.server.tcp_port)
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
        frame = encode_frame({"type": "hello", "protocol": 1, "username": "Ana"})
        for byte in frame:  # one byte per TCP write
            a.send_raw(bytes([byte]))
            time.sleep(0.002)
        welcome = a.expect("welcome")
        self.assertEqual(welcome["udp_port"], self.server.server.udp_port)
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
        a.sock.shutdown(socket.SHUT_RDWR)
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
        spoofer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            from netvoice.protocol import encode_packet
            spoofer.sendto(encode_packet(3, a.client_id, 1, burst, 0, bytes(640)), a.udp_address)
            spoofer.sendto(b"\x00" * 30, a.udp_address)
            spoofer.sendto(b"NV" + b"\x00" * 2000, a.udp_address)
        finally:
            spoofer.close()
        self.assertIsNone(b.recv_audio(0.3))
        stats = self.server.stats
        self.assertEqual(stats.get("audio_drop_unregistered"), 1)
        self.assertEqual(stats.get("udp_invalid_bad_magic"), 1)
        self.assertGreaterEqual(stats.get("udp_invalid_bad_version", 0) + stats.get("udp_invalid_bad_length", 0), 1)

    def test_server_shutdown_sends_bye(self) -> None:
        a = self.client("Ana", udp=False)
        self.server.stop()
        self.assertEqual(a.expect("bye")["reason"], "shutdown")
        self.assertTrue(a.closed.wait(2))


if __name__ == "__main__":
    unittest.main()

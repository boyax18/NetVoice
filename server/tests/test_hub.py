import json
import unittest
from typing import Any

import support
from netvoice.hub import ReplayWindow, TokenBucket
from netvoice.protocol import (
    PT_AUDIO,
    PT_CHALLENGE,
    PT_REGISTER,
    PT_REGISTER_ACK,
    decode_audio_inner,
    decode_header,
    encode_header,
)


def _number(datagram: bytes) -> int:
    """The packet number in a datagram's header."""
    return int.from_bytes(datagram[8:16], "big")

HubHarness = support.HubHarness


class RegistryTests(unittest.TestCase):
    """NET-01: identification, unique ids, registry, heartbeat, cleanup."""

    def setUp(self) -> None:
        self.h = HubHarness()

    def hello(self, **message):
        message.setdefault("type", "hello")
        return self.h.hub.hello(object(), json.dumps(message).encode())

    def test_welcome_contents_and_unique_ids(self) -> None:
        a = self.h.connect("Ana", udp=False)
        b = self.h.connect("Ben", udp=False)
        self.assertNotEqual(a.id, b.id)
        welcome = self.h.last(a, "welcome")
        self.assertEqual(welcome["client_id"], a.id)
        self.assertEqual(welcome["protocol"], 2)
        self.assertEqual(welcome["udp_port"], 6001)
        self.assertNotIn("udp_token", welcome)  # replaced by authenticated voice keys
        self.assertEqual(welcome["voice"]["cipher"], "AES-256-GCM")
        self.assertEqual(welcome["voice"]["epoch"], 0)
        self.assertEqual(len(welcome["session_token"]), 32)
        self.assertEqual(welcome["floor_scope"], "session")
        self.assertEqual(welcome["audio"]["frame_bytes"], 640)
        roster = self.h.last(a, "roster")
        self.assertEqual([u["name"] for u in roster["users"]], ["Ana", "Ben"])
        self.assertEqual([g["name"] for g in roster["groups"]], ["General", "Staff", "Trainees"])

    def test_rejections(self) -> None:
        self.h.connect("Ana", udp=False)
        cases = [
            ({"type": "ping", "t": 1}, "hello_required"),
            ({"protocol": 1, "username": "X"}, "unsupported_protocol"),
            ({"protocol": 3, "username": "X"}, "unsupported_protocol"),
            ({"protocol": 2, "username": "bad/name"}, "invalid_username"),
            ({"protocol": 2, "username": " ana "}, "username_taken"),
            ({"protocol": 2, "username": "ANA", "resume_token": "0" * 32}, "username_taken"),
        ]
        for message, code in cases:
            with self.subTest(code):
                client, error = self.hello(**message)
                self.assertIsNone(client)
                self.assertEqual(error["code"], code)
                self.assertTrue(error["fatal"])
        client, error = self.h.hub.hello(object(), b"garbage")
        self.assertEqual(error["code"], "hello_required")

    def test_server_full(self) -> None:
        h = HubHarness(max_clients=2)
        h.connect("A", udp=False)
        h.connect("B", udp=False)
        client, error = h.hub.hello(object(), support.body(type="hello", protocol=2, username="C"))
        self.assertEqual(error["code"], "server_full")

    def test_resume_token_replaces_stale_connection(self) -> None:
        ana = self.h.connect("Ana")
        self.h.frame(ana, type="join", session_id=1)
        token = ana.session_token
        new = self.h.connect("ana", resume_token=token)
        self.assertNotEqual(new.id, ana.id)
        self.assertIn({"type": "bye", "reason": "replaced"}, self.h.sent[ana.id])
        self.assertIn(ana.id, self.h.closed)
        self.assertNotIn(ana.id, self.h.hub.clients)
        self.assertEqual(len(self.h.hub.sessions[1].members), 0)

    def test_ping_pong_and_second_hello(self) -> None:
        a = self.h.connect("Ana", udp=False)
        self.h.frame(a, type="ping", t=77)
        self.assertEqual(self.h.last(a, "pong"), {"type": "pong", "t": 77})
        self.h.frame(a, type="hello", protocol=2, username="Ana")
        self.assertEqual(self.h.last(a, "error")["code"], "already_registered")

    def test_invalid_messages_nonfatal_until_limit(self) -> None:
        a = self.h.connect("Ana", udp=False)
        for _ in range(20):
            self.h.hub.frame(a, b"{bad json")
        self.assertEqual(len(self.h.messages(a, "error")), 20)
        self.assertTrue(a.open)
        self.h.hub.frame(a, support.body(type="nope"))
        self.assertFalse(a.open)
        self.assertEqual(self.h.last(a, "bye")["reason"], "protocol_error")

    def test_control_rate_limit(self) -> None:
        a = self.h.connect("Ana", udp=False)
        for i in range(41):
            self.h.frame(a, type="ping", t=i)
        self.assertFalse(a.open)
        self.assertEqual(self.h.last(a, "bye")["reason"], "rate_limited")

    def test_heartbeat_timeout(self) -> None:
        a = self.h.connect("Ana", udp=False)
        b = self.h.connect("Ben", udp=False)
        self.h.now += 10
        self.h.frame(b, type="ping", t=1)
        self.h.now += 6  # Ana silent 16 s, Ben 6 s
        self.h.hub.tick()
        self.assertFalse(a.open)
        self.assertTrue(b.open)
        self.assertEqual(self.h.last(a, "bye")["reason"], "timeout")
        self.assertEqual([u["name"] for u in self.h.last(b, "roster")["users"]], ["Ben"])

    def test_disconnect_cleanup_is_idempotent(self) -> None:
        a = self.h.connect("Ana")
        b = self.h.connect("Ben")
        self.h.frame(a, type="join", session_id=1)
        self.h.frame(b, type="join", session_id=1)
        self.h.frame(a, type="talk_request", session_id=1)
        self.h.hub.drop(a)
        self.h.hub.drop(a)
        session = self.h.hub.sessions[1]
        self.assertIsNone(session.speaker)
        self.assertEqual(list(session.members), [b.id])
        self.assertIsNone(a.udp_addr)
        self.assertEqual(self.h.closed.count(a.id), 1)
        self.assertIsNone(self.h.last(b, "session")["session"]["speaker_id"])


class UdpTests(unittest.TestCase):
    """NET-03: endpoint registration and validated relay."""

    def setUp(self) -> None:
        self.h = HubHarness()
        self.a = self.h.connect("Ana")
        self.b = self.h.connect("Ben")
        self.c = self.h.connect("Cy")
        for client in (self.a, self.b, self.c):
            self.h.frame(client, type="join", session_id=1)
        self.h.frame(self.a, type="talk_request", session_id=1)
        self.burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.h.clear()

    def test_register_ack_and_endpoint_update(self) -> None:
        d = self.h.connect("Dee", udp=False)
        register = self.h.sealed_register(d)
        self.h.hub.datagram(register, ("1.2.3.4", 5555))
        self.assertIsNone(d.udp_addr)  # an authentic REGISTER alone does not set the endpoint
        echoed, value = self.h.challenge_to(d, ("1.2.3.4", 5555))
        self.assertEqual(echoed, _number(register))
        self.h.hub.datagram(self.h.sealed_response(d, value), ("1.2.3.4", 5555))
        self.assertEqual(d.udp_addr, ("1.2.3.4", 5555))
        ack_type, inner = self.h.keys[d.id].open(self.h.datagrams[-1][0])
        self.assertEqual(ack_type, PT_REGISTER_ACK)
        self.assertEqual(int.from_bytes(inner, "big"), _number(register))  # echoes the REGISTER
        self.h.clear()
        keepalive = self.h.sealed_register(d)
        self.h.hub.datagram(keepalive, ("1.2.3.4", 5555))  # from the validated endpoint: acknowledged at once
        [(data, to)] = self.h.datagrams
        self.assertEqual((self.h.keys[d.id].open(data), to), ((PT_REGISTER_ACK, _number(keepalive).to_bytes(8, "big")),
                                                               ("1.2.3.4", 5555)))
        self.h.register(d, ("1.2.3.4", 6666))  # NAT rebinding: the new address answers its own challenge
        self.assertEqual(d.udp_addr, ("1.2.3.4", 6666))

    def test_register_rejected_without_the_clients_key(self) -> None:
        d = self.h.connect("Dee", udp=False)
        self.h.clear()
        genuine = self.h.sealed_register(d)
        forged_tag = genuine[:-1] + bytes([genuine[-1] ^ 1])
        unknown_key = encode_header(PT_REGISTER, 0x0BADF00D, 0) + bytes(16)
        self.h.hub.datagram(forged_tag, ("1.2.3.4", 1))
        self.h.hub.datagram(unknown_key, ("1.2.3.4", 1))
        self.assertEqual(self.h.datagrams, [])  # not even a challenge
        self.assertIsNone(d.udp_addr)
        self.h.register(d, ("1.2.3.4", 2))
        self.assertEqual(d.udp_addr, ("1.2.3.4", 2))
        self.h.clear()
        replay_target = self.h.sealed_register(d)
        self.h.hub.datagram(replay_target, ("1.2.3.4", 2))
        self.h.hub.datagram(replay_target, ("6.6.6.6", 9))  # a captured REGISTER replayed from elsewhere
        self.assertEqual(d.udp_addr, ("1.2.3.4", 2))
        self.assertEqual([to for _, to in self.h.datagrams], [("1.2.3.4", 2)])  # one ACK; no challenge for the replay
        stats = self.h.hub.stats
        self.assertEqual((stats["udp_auth_failed"], stats["udp_unknown_key"], stats["udp_replay"]), (1, 1, 1))

    def test_copied_register_cannot_move_the_endpoint(self) -> None:
        """S-UDP-10: a copy of a fresh REGISTER that reaches the server first from another address."""
        home, elsewhere = self.a.udp_addr, ("6.6.6.6", 9)
        fresh = self.h.sealed_register(self.a)
        self.h.hub.datagram(fresh, elsewhere)  # the copy wins the race
        self.h.hub.datagram(fresh, home)  # the original arrives second: a replay
        self.assertEqual(self.a.udp_addr, home)
        sent = {to: decode_header(data).type for data, to in self.h.datagrams}
        self.assertEqual(sent, {elsewhere: PT_CHALLENGE, home: PT_CHALLENGE})  # the candidate and the probe
        self.h.hub.datagram(self.h.sealed_audio(self.a, 1, self.burst, 0), home)  # voice keeps flowing meanwhile
        self.assertEqual(len(self.h.received_audio(self.b)), 1)
        _, probe = self.h.challenge_to(self.a, home)
        self.h.hub.datagram(self.h.sealed_response(self.a, probe), home)  # the phone answers the probe
        self.assertEqual(self.a.udp_addr, home)
        self.assertEqual(self.h.received_acks(self.a), [_number(fresh)])  # the phone still gets its ACK
        _, value = self.h.challenge_to(self.a, elsewhere)
        self.h.hub.datagram(self.h.sealed_response(self.a, value), elsewhere)  # too late: the candidate was abandoned
        self.assertEqual(self.a.udp_addr, home)
        stats = self.h.hub.stats
        self.assertEqual((stats["udp_endpoint_kept"], stats["udp_response_unexpected"]), (1, 1))

    def test_relayed_challenge_answer_returns_to_the_validated_endpoint(self) -> None:
        """An attacker that relays the challenge to the phone and its answer back cannot keep the endpoint."""
        home, relay = self.a.udp_addr, ("6.6.6.6", 9)
        self.h.hub.datagram(self.h.sealed_register(self.a), relay)
        _, value = self.h.challenge_to(self.a, relay)
        _, probe = self.h.challenge_to(self.a, home)
        self.h.hub.datagram(self.h.sealed_response(self.a, value), relay)  # the phone's answer, forwarded first
        self.assertEqual(self.a.udp_addr, relay)
        self.h.hub.datagram(self.h.sealed_response(self.a, probe), home)  # the phone still answers at home
        self.assertEqual(self.a.udp_addr, home)
        self.assertEqual(self.h.hub.stats["udp_endpoint_kept"], 1)

    def test_network_change_moves_the_endpoint_when_the_old_one_is_silent(self) -> None:
        home, moved = self.a.udp_addr, ("10.9.9.9", 7000)
        self.h.register(self.a, moved)  # the old address no longer answers (Wi-Fi roam, NAT rebinding)
        self.assertEqual(self.a.udp_addr, moved)
        self.h.now += 6  # the unanswered probe expires
        self.h.clear()
        self.h.hub.datagram(self.h.sealed_audio(self.a, 1, self.burst, 0), moved)
        self.assertEqual(len(self.h.received_audio(self.b)), 1)
        self.assertNotEqual(home, moved)

    def test_challenge_answers_are_checked(self) -> None:
        d = self.h.connect("Dee", udp=False)
        addr = ("1.2.3.4", 5555)
        self.h.hub.datagram(self.h.sealed_register(d), addr)
        _, value = self.h.challenge_to(d, addr)
        wrong = bytes(b ^ 1 for b in value)
        self.h.hub.datagram(self.h.sealed_response(d, wrong), addr)  # wrong challenge
        self.h.hub.datagram(self.h.sealed_response(d, value), ("1.2.3.4", 5556))  # another address
        self.assertIsNone(d.udp_addr)
        right = self.h.sealed_response(d, value)
        forged = right[:-1] + bytes([right[-1] ^ 1])
        self.h.hub.datagram(forged, addr)  # without the uplink key
        self.h.hub.datagram(encode_header(PT_CHALLENGE, 1, 0) + bytes(40), addr)  # challenges only go to clients
        self.assertIsNone(d.udp_addr)
        self.h.hub.datagram(right, addr)
        self.assertEqual(d.udp_addr, addr)
        self.h.hub.datagram(right, addr)  # replayed answer
        late = self.h.connect("Eve", udp=False)
        self.h.hub.datagram(self.h.sealed_register(late), addr)
        _, late_value = self.h.challenge_to(late, addr)
        self.h.now += 6  # answered after the 5 s deadline
        self.h.hub.datagram(self.h.sealed_response(late, late_value), addr)
        self.assertIsNone(late.udp_addr)
        stats = self.h.hub.stats
        self.assertEqual((stats["udp_challenge_failed"], stats["udp_response_unexpected"], stats["udp_auth_failed"],
                          stats["udp_unexpected_type"]), (2, 2, 1, 1))

    def test_a_copied_answer_from_another_address_does_not_use_up_the_genuine_one(self) -> None:
        d = self.h.connect("Dee", udp=False)
        addr = ("1.2.3.4", 5555)
        self.h.hub.datagram(self.h.sealed_register(d), addr)
        _, value = self.h.challenge_to(d, addr)
        answer = self.h.sealed_response(d, value)
        self.h.hub.datagram(answer, ("6.6.6.6", 9))  # dropped before decryption
        self.h.hub.datagram(answer, addr)
        self.assertEqual(d.udp_addr, addr)
        self.assertEqual(self.h.hub.stats["udp_replay"], 0)

    def test_audio_forwarded_to_other_members_only_with_their_own_keys(self) -> None:
        pcm = bytes(range(256)) * 2 + bytes(128)
        sealed = self.h.sealed_audio(self.a, 1, self.burst, 0, pcm)
        self.h.hub.datagram(sealed, self.a.udp_addr)
        self.assertCountEqual(self.h.audio_recipients(), [self.b.udp_addr, self.c.udp_addr])
        copies = [data for data, _ in self.h.datagrams]
        self.assertNotIn(sealed, copies)  # re-encrypted per listener, never forwarded as received
        self.assertNotEqual(copies[0][16:], copies[1][16:])
        for listener in (self.b, self.c):
            [packet] = self.h.received_audio(listener)
            self.assertEqual((packet.client_id, packet.session_id, packet.burst_id, packet.sequence, packet.payload),
                             (self.a.id, 1, self.burst, 0, pcm))

    def test_rejections(self) -> None:
        a = self.a
        cases = [
            (lambda: self.h.audio(a, 1, self.burst, 1, addr=("6.6.6.6", 1)), "audio_drop_unregistered"),
            (lambda: self.h.audio(self.b, 1, self.burst, 1), "audio_drop_not_speaker"),
            (lambda: self.h.audio(a, 2, self.burst, 1), "audio_drop_wrong_session"),
            (lambda: self.h.audio(a, 1, self.burst + 1, 1), "audio_drop_stale_burst"),
            (lambda: self.h.hub.datagram(b"NV\x02\x03garbage", a.udp_addr), "udp_invalid_truncated"),
            (lambda: self.h.hub.datagram(encode_header(PT_REGISTER_ACK, 1, 0) + bytes(24), a.udp_addr),
             "udp_unexpected_type"),
            (lambda: self.h.hub.datagram(self.h.sealed_audio(a, 1, self.burst, 1, speaker_id=self.b.id), a.udp_addr),
             "audio_drop_wrong_sender"),
        ]
        for action, stat in cases:
            with self.subTest(stat):
                action()
                self.assertEqual(self.h.hub.stats[stat], 1)
        self.assertEqual(self.h.datagrams, [])

    def test_replay_and_duplicates(self) -> None:
        for seq in (5, 5, 3, 3, 6):
            self.h.audio(self.a, 1, self.burst, seq)
        self.assertEqual(self.h.hub.stats["audio_accepted"], 3)  # 5, 3, 6
        self.assertEqual(self.h.hub.stats["audio_drop_replay"], 2)
        for seq in range(7, 80):
            self.h.now += 0.02
            self.h.audio(self.a, 1, self.burst, seq)
        self.h.audio(self.a, 1, self.burst, 10)  # more than 64 behind 79
        self.assertEqual(self.h.hub.stats["audio_drop_replay"], 3)

    def test_rate_limit(self) -> None:
        for seq in range(40):  # 40 packets at one instant; bucket holds 25
            self.h.audio(self.a, 1, self.burst, seq)
        self.assertEqual(self.h.hub.stats["audio_accepted"], 25)
        self.assertEqual(self.h.hub.stats["audio_drop_rate_limited"], 15)

    def test_normal_audio_cadence_does_not_hit_rate_limit(self) -> None:
        for seq in range(500):
            self.h.now += 0.02
            self.h.audio(self.a, 1, self.burst, seq)
        self.assertEqual(self.h.hub.stats["audio_accepted"], 500)
        self.assertEqual(self.h.hub.stats["audio_drop_rate_limited"], 0)

    def test_duplicate_frames_do_not_deplete_audio_budget(self) -> None:
        for _ in range(40):
            self.h.audio(self.a, 1, self.burst, 0)
        self.h.audio(self.a, 1, self.burst, 1)
        self.assertEqual(self.h.hub.stats["audio_accepted"], 2)
        self.assertEqual(self.h.hub.stats["audio_drop_replay"], 39)
        self.assertEqual(self.h.hub.stats["audio_drop_rate_limited"], 0)

    def test_listener_without_endpoint_is_skipped(self) -> None:
        self.c.udp_addr = None
        self.h.audio(self.a, 1, self.burst, 0)
        self.assertEqual(self.h.audio_recipients(), [self.b.udp_addr])


class FloorTests(unittest.TestCase):
    """PTT-02 / SES-03: speaking permission, timeouts, independent sessions."""

    def setUp(self) -> None:
        self.h = HubHarness(max_talk_ms=60000)
        self.a, self.b, self.c, self.d = (self.h.connect(n) for n in ("Ana", "Ben", "Cy", "Dee"))
        for client in (self.a, self.b):
            self.h.frame(client, type="join", session_id=1)

    def test_grant_deny_release(self) -> None:
        self.h.frame(self.a, type="talk_request", session_id=1)
        grant = self.h.last(self.a, "talk_granted")
        self.assertEqual(grant["max_ms"], 60000)
        snap = self.h.last(self.b, "session")["session"]
        self.assertEqual((snap["speaker_id"], snap["speaker_name"], snap["burst_id"]),
                         (self.a.id, "Ana", grant["burst_id"]))
        roster = self.h.last(self.c, "roster")
        self.assertTrue(next(u for u in roster["users"] if u["id"] == self.a.id)["speaking"])
        self.assertEqual(roster["groups"][0]["speaker_id"], self.a.id)

        self.h.frame(self.b, type="talk_request", session_id=1)
        denied = self.h.last(self.b, "talk_denied")
        self.assertEqual((denied["reason"], denied["speaker_id"]), ("busy", self.a.id))

        self.h.frame(self.a, type="talk_request", session_id=1)  # idempotent
        self.assertEqual(self.h.messages(self.a, "talk_granted")[-1]["burst_id"], grant["burst_id"])

        self.h.frame(self.a, type="talk_release", session_id=1, burst_id=grant["burst_id"] + 5)
        self.assertIs(self.h.hub.sessions[1].speaker, self.a)  # stale release ignored
        self.h.frame(self.a, type="talk_release", session_id=1, burst_id=grant["burst_id"])
        self.assertIsNone(self.h.hub.sessions[1].speaker)
        self.assertIsNone(self.h.last(self.b, "session")["session"]["speaker_id"])

        self.h.frame(self.b, type="talk_request", session_id=1)
        second = self.h.last(self.b, "talk_granted")
        self.assertGreater(second["burst_id"], grant["burst_id"])

    def test_request_rules(self) -> None:
        self.h.frame(self.c, type="talk_request", session_id=1)  # not a member
        self.assertEqual(self.h.last(self.c, "talk_denied")["reason"], "not_member")
        e = self.h.connect("Eve", udp=False)
        self.h.frame(e, type="join", session_id=1)
        self.h.frame(e, type="talk_request", session_id=1)
        self.assertEqual(self.h.last(e, "talk_denied")["reason"], "udp_not_registered")

    def test_timeout_revokes(self) -> None:
        self.h.frame(self.a, type="talk_request", session_id=1)
        burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.h.now += 59.9
        self.h.frame(self.a, type="ping", t=1)
        self.h.frame(self.b, type="ping", t=1)
        self.h.hub.tick()
        self.assertIs(self.h.hub.sessions[1].speaker, self.a)
        self.h.now += 0.2
        self.h.hub.tick()
        self.assertEqual(self.h.last(self.a, "talk_revoked"),
                         {"type": "talk_revoked", "session_id": 1, "burst_id": burst, "reason": "timeout"})
        self.assertIsNone(self.h.hub.sessions[1].speaker)
        self.h.clear()
        self.h.audio(self.a, 1, burst, 100)
        self.assertEqual(self.h.datagrams, [])

    def test_speaker_disconnect_releases(self) -> None:
        self.h.frame(self.a, type="talk_request", session_id=1)
        self.h.hub.drop(self.a)
        self.assertIsNone(self.h.hub.sessions[1].speaker)
        self.h.frame(self.b, type="talk_request", session_id=1)
        self.assertEqual(self.h.last(self.b, "talk_granted")["session_id"], 1)

    def test_independent_sessions_speak_concurrently(self) -> None:
        for client in (self.c, self.d):
            self.h.frame(client, type="join", session_id=2)
        self.h.frame(self.a, type="talk_request", session_id=1)
        self.h.frame(self.c, type="talk_request", session_id=2)
        b1 = self.h.last(self.a, "talk_granted")["burst_id"]
        b2 = self.h.last(self.c, "talk_granted")["burst_id"]
        self.h.clear()
        self.h.audio(self.a, 1, b1, 0)
        self.assertEqual(self.h.audio_recipients(), [self.b.udp_addr])
        self.h.clear()
        self.h.audio(self.c, 2, b2, 0)
        self.assertEqual(self.h.audio_recipients(), [self.d.udp_addr])

    def test_global_floor_mode(self) -> None:
        h = HubHarness(floor_scope="global")
        a, b, c = (h.connect(n) for n in ("Ana", "Ben", "Cy"))
        h.frame(a, type="join", session_id=1)
        h.frame(b, type="join", session_id=2)
        h.frame(c, type="join", session_id=2)
        self.assertEqual(h.last(a, "welcome")["floor_scope"], "global")
        h.frame(a, type="talk_request", session_id=1)
        h.frame(b, type="talk_request", session_id=2)
        denied = h.last(b, "talk_denied")
        self.assertEqual((denied["reason"], denied["speaker_id"]), ("global_busy", a.id))
        h.frame(a, type="talk_release", session_id=1, burst_id=h.last(a, "talk_granted")["burst_id"])
        h.frame(b, type="talk_request", session_id=2)
        self.assertEqual(h.last(b, "talk_granted")["session_id"], 2)


class SessionTests(unittest.TestCase):
    """SES-01/02/04: direct and group sessions, isolation, cleanup."""

    def setUp(self) -> None:
        self.h = HubHarness()
        self.a, self.b, self.c, self.d = (self.h.connect(n) for n in ("Ana", "Ben", "Cy", "Dee"))

    def test_heartbeats_keep_a_lobby_user_online_without_channel_membership(self) -> None:
        h = HubHarness()
        idle = h.connect("Idle", udp=False)
        member = h.connect("Member")
        h.frame(member, type="join", session_id=1)
        for ping in range(1, 10):
            h.now += 5
            for client in (idle, member):
                h.frame(client, type="ping", t=ping)
            h.hub.tick()
        self.assertEqual(h.last(idle, "pong")["t"], 9)
        self.assertTrue(idle.open)
        self.assertIsNone(idle.session)
        self.assertIn({"id": idle.id, "name": idle.name, "session_id": None, "speaking": False},
                      h.last(member, "roster")["users"])
        self.assertTrue(all(idle.id not in session.members for session in h.hub.sessions.values()))

    def test_group_join_switch_and_leave(self) -> None:
        self.h.frame(self.a, type="join", session_id=1)
        msg = self.h.last(self.a, "session")
        self.assertEqual((msg["reason"], msg["session"]["kind"], msg["session"]["name"]), ("joined", "group", "General"))
        self.h.frame(self.b, type="join", session_id=1)
        self.assertEqual(self.h.last(self.a, "session")["reason"], "updated")
        self.assertEqual(len(self.h.last(self.a, "session")["session"]["members"]), 2)
        self.h.frame(self.a, type="join", session_id=2)
        self.assertEqual(self.h.last(self.a, "session")["session"]["id"], 2)
        self.assertEqual([m["id"] for m in self.h.last(self.b, "session")["session"]["members"]], [self.b.id])
        self.h.frame(self.a, type="leave")
        self.assertEqual(self.h.last(self.a, "session"), {"type": "session", "reason": "left", "session": None})
        self.assertEqual(len(self.h.hub.sessions[2].members), 0)

    def test_join_errors(self) -> None:
        self.h.frame(self.a, type="join", session_id=99)
        self.assertEqual(self.h.last(self.a, "error")["code"], "unknown_session")
        direct_id = self.h.open_call(self.b, self.c)
        self.h.frame(self.a, type="join", session_id=direct_id)
        self.assertEqual(self.h.last(self.a, "error")["code"], "not_a_group")
        self.assertNotIn(self.a.id, self.h.hub.sessions[direct_id].members)

    def test_group_one_speaker_many_listeners(self) -> None:
        for client in (self.a, self.b, self.c):
            self.h.frame(client, type="join", session_id=1)
        self.h.frame(self.d, type="join", session_id=2)
        self.h.frame(self.a, type="talk_request", session_id=1)
        burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.h.clear()
        self.h.audio(self.a, 1, burst, 0)
        self.assertCountEqual(self.h.audio_recipients(), [self.b.udp_addr, self.c.udp_addr])

    def test_direct_call_reaches_only_peer(self) -> None:
        for client in (self.a, self.b, self.c, self.d):
            self.h.frame(client, type="join", session_id=1)
        sid = self.h.open_call(self.a, self.b)
        sa, sb = self.h.last(self.a, "session"), self.h.last(self.b, "session")
        self.assertEqual((sa["reason"], sb["reason"]), ("call", "call"))
        self.assertEqual(sa["session"]["kind"], "direct")
        self.assertGreaterEqual(sid, 1000)
        self.assertEqual(sa["session"], sb["session"])
        self.assertEqual([m["id"] for m in self.h.last(self.c, "session")["session"]["members"]],
                         [self.c.id, self.d.id])
        self.h.frame(self.a, type="talk_request", session_id=sid)
        burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.h.clear()
        self.h.audio(self.a, sid, burst, 0)
        self.assertEqual(self.h.audio_recipients(), [self.b.udp_addr])

    def test_direct_session_end_returns_both_users_to_their_previous_groups(self) -> None:
        for action in ("leave_caller", "leave_callee", "drop"):
            with self.subTest(action):
                self.h.frame(self.a, type="join", session_id=1)
                self.h.frame(self.b, type="join", session_id=2)
                sid = self.h.open_call(self.a, self.b)
                self.assertEqual(len(self.h.hub.sessions[1].members), 0)
                if action == "leave_caller":
                    self.h.frame(self.a, type="leave")
                elif action == "leave_callee":
                    self.h.frame(self.b, type="leave")
                else:
                    self.h.hub.drop(self.b)
                self.assertNotIn(sid, self.h.hub.sessions)
                end_a = self.h.last(self.a, "session")
                self.assertEqual((end_a["reason"], end_a["session"]["id"]), ("call_ended", 1))
                self.assertIs(self.a.session, self.h.hub.sessions[1])
                if action == "drop":
                    self.assertNotIn(self.b.id, self.h.hub.sessions[2].members)
                    self.assertIsNone(self.b.return_group)
                    continue
                end_b = self.h.last(self.b, "session")
                self.assertEqual((end_b["reason"], end_b["session"]["id"]), ("call_ended", 2))
                self.assertIsNone(self.a.return_group)
                self.assertIsNone(self.b.return_group)

    def test_direct_session_end_returns_to_lobby_without_previous_group(self) -> None:
        self.h.frame(self.b, type="join", session_id=2)
        self.h.open_call(self.a, self.b)  # Ana was in the lobby
        self.h.frame(self.b, type="leave")
        self.assertEqual(self.h.last(self.a, "session"), {"type": "session", "reason": "call_ended", "session": None})
        self.assertIsNone(self.a.session)
        self.assertEqual(self.b.session.id, 2)

    def test_call_to_idle_peer_opens_immediately_and_restores_both_states(self) -> None:
        self.h.frame(self.a, type="join", session_id=1)
        self.h.clear()
        self.h.frame(self.a, type="call", user_id=self.b.id)
        direct = self.a.session
        self.assertEqual(direct.kind, "direct")
        self.assertIs(self.b.session, direct)
        self.assertEqual(self.h.last(self.b, "session")["reason"], "call")
        self.assertEqual(self.h.messages(self.a, "invite") + self.h.messages(self.b, "invite"), [])
        self.assertEqual(self.h.hub.invitations, {})
        self.assertNotIn(self.a.id, self.h.hub.sessions[1].members)
        invite = self.h.invite(self.c, self.b)
        self.h.frame(self.b, type="join", session_id=2)
        self.assertEqual(self.h.last(self.b, "error")["code"], "already_in_call")
        self.assertIs(self.b.session, direct)
        self.assertNotIn(self.b.id, self.h.hub.sessions[2].members)
        self.h.frame(self.b, type="leave")
        self.assertEqual(self.h.last(self.c, "invite_closed")["invite_id"], invite)
        self.assertEqual(self.h.last(self.c, "invite_closed")["reason"], "session_changed")
        self.assertIs(self.a.session, self.h.hub.sessions[1])
        self.assertIsNone(self.b.session)
        self.assertTrue(self.b.open)
        self.assertNotIn(direct.id, self.h.hub.sessions)

    def test_call_to_idle_user_waits_for_the_callers_channel_to_clear(self) -> None:
        for member in (self.a, self.c):
            self.h.frame(member, type="join", session_id=1)
        for speaker in (self.a, self.c):
            with self.subTest(speaker=speaker.name):
                self.h.frame(speaker, type="talk_request", session_id=1)
                grant = self.h.last(speaker, "talk_granted")
                self.h.frame(self.a, type="call", user_id=self.b.id)
                self.assertEqual(self.h.last(self.a, "error")["code"], "speaking")
                self.assertIs(self.a.session.speaker, speaker)
                self.assertIsNone(self.b.session)
                self.h.frame(speaker, type="talk_release", session_id=1, burst_id=grant["burst_id"])
        self.h.frame(self.a, type="call", user_id=self.b.id)
        self.assertEqual(self.a.session.kind, "direct")
        self.assertIs(self.b.session, self.a.session)

    def test_end_private_call_waits_for_the_active_burst(self) -> None:
        sid = self.h.open_call(self.a, self.b)
        self.h.frame(self.a, type="talk_request", session_id=sid)
        burst = self.h.last(self.a, "talk_granted")["burst_id"]
        for client in (self.a, self.b):
            self.h.frame(client, type="leave")
            self.assertEqual(self.h.last(client, "error")["code"], "speaking")
        self.assertIs(self.h.hub.sessions[sid].speaker, self.a)
        self.h.clear()
        self.h.audio(self.a, sid, burst, 0)
        self.assertEqual(self.h.audio_recipients(), [self.b.udp_addr])
        self.h.frame(self.a, type="talk_release", session_id=sid, burst_id=burst)
        self.h.frame(self.b, type="leave")
        self.assertIsNone(self.a.session)
        self.assertIsNone(self.b.session)
        self.assertNotIn(sid, self.h.hub.sessions)

    def test_group_audio_resumes_after_returning(self) -> None:
        for client in (self.a, self.b, self.c):
            self.h.frame(client, type="join", session_id=1)
        self.h.open_call(self.a, self.b)
        self.h.frame(self.c, type="talk_request", session_id=1)
        burst = self.h.last(self.c, "talk_granted")["burst_id"]
        self.h.clear()
        self.h.audio(self.c, 1, burst, 0)
        self.assertEqual(self.h.audio_recipients(), [])  # Ana and Ben are in their call
        self.h.frame(self.a, type="leave")
        self.h.clear()
        self.h.audio(self.c, 1, burst, 1)
        self.assertCountEqual(self.h.audio_recipients(), [self.a.udp_addr, self.b.udp_addr])

    def test_switching_session_stops_old_audio_and_new_call_closes_old(self) -> None:
        for client in (self.a, self.b, self.c):
            self.h.frame(client, type="join", session_id=1)
        self.h.frame(self.a, type="talk_request", session_id=1)
        burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.h.frame(self.b, type="join", session_id=2)  # listener switches away
        self.h.clear()
        self.h.audio(self.a, 1, burst, 0)
        self.assertEqual(self.h.audio_recipients(), [self.c.udp_addr])
        self.h.frame(self.a, type="join", session_id=2)  # speaker switches: floor released
        self.assertIsNone(self.h.hub.sessions[1].speaker)
        self.h.clear()
        self.h.audio(self.a, 1, burst, 1)
        self.h.audio(self.a, 2, burst, 1)
        self.assertEqual(self.h.datagrams, [])
        # stale packets from the old burst never enter a new burst
        self.h.frame(self.a, type="talk_request", session_id=2)
        new_burst = self.h.last(self.a, "talk_granted")["burst_id"]
        self.assertNotEqual(new_burst, burst)
        self.h.audio(self.a, 2, burst, 2)
        self.assertEqual(self.h.datagrams, [])
        self.h.audio(self.a, 2, new_burst, 0)
        self.assertEqual(self.h.audio_recipients(), [self.b.udp_addr])

    def test_calling_from_direct_session_to_idle_reuses_original_group(self) -> None:
        self.h.frame(self.a, type="join", session_id=2)
        sid = self.h.open_call(self.a, self.b)
        self.h.frame(self.a, type="call", user_id=self.b.id)  # same peer: idempotent
        self.assertEqual(self.h.last(self.a, "session")["reason"], "call")
        self.assertEqual(self.a.session.id, sid)
        new_sid = self.h.open_call(self.a, self.c)
        self.assertNotEqual(new_sid, sid)
        self.assertNotIn(sid, self.h.hub.sessions)
        self.assertIsNone(self.b.session)
        self.assertEqual(self.h.last(self.b, "session")["reason"], "call_ended")
        self.h.frame(self.c, type="leave")
        self.assertEqual(self.a.session.id, 2)
        self.assertIsNone(self.c.session)


class InvitationTests(unittest.TestCase):
    """SES-01: consent-based direct calls (invitation, accept/decline/cancel, expiry, conflicts)."""

    def setUp(self) -> None:
        self.h = HubHarness()
        self.a, self.b, self.c, self.d = (self.h.connect(n) for n in ("Ana", "Ben", "Cy", "Dee"))
        for client in (self.a, self.b, self.c, self.d):
            self.h.frame(client, type="join", session_id=1)
        self.h.clear()

    def assert_in_general(self, *clients: Any) -> None:
        for client in clients:
            self.assertIs(client.session, self.h.hub.sessions[1], client.name)

    def closed(self, client: Any) -> dict[str, Any]:
        return self.h.last(client, "invite_closed")

    def test_invitation_keeps_both_users_in_their_sessions(self) -> None:
        self.h.frame(self.a, type="call", user_id=self.b.id)
        out, inc = self.h.last(self.a, "invite"), self.h.last(self.b, "invite")
        self.assertEqual(out, {"type": "invite", "invite_id": inc["invite_id"], "direction": "outgoing",
                               "peer_id": self.b.id, "peer_name": "Ben", "timeout_ms": 30000})
        self.assertEqual(inc, {"type": "invite", "invite_id": out["invite_id"], "direction": "incoming",
                               "peer_id": self.a.id, "peer_name": "Ana", "timeout_ms": 30000})
        self.assert_in_general(self.a, self.b)
        self.assertEqual(self.h.messages(self.a, "session") + self.h.messages(self.b, "session"), [])
        self.assertEqual(self.h.messages(self.c, "invite"), [])
        # General audio still reaches the invited user while the invitation is pending
        self.h.frame(self.c, type="talk_request", session_id=1)
        burst = self.h.last(self.c, "talk_granted")["burst_id"]
        self.h.clear()
        self.h.audio(self.c, 1, burst, 0)
        self.assertCountEqual(self.h.audio_recipients(), [self.a.udp_addr, self.b.udp_addr, self.d.udp_addr])

    def test_accept_opens_direct_session(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="call_accept", invite_id=invite_id)
        for client, peer in ((self.a, self.b), (self.b, self.a)):
            self.assertEqual(self.closed(client), {"type": "invite_closed", "invite_id": invite_id,
                                                   "reason": "accepted", "peer_id": peer.id, "peer_name": peer.name})
            self.assertEqual(self.h.last(client, "session")["reason"], "call")
        self.assertEqual(self.a.session.kind, "direct")
        self.assertIs(self.a.session, self.b.session)
        self.assertEqual(self.a.session.name, "Ana ↔ Ben")
        self.assertEqual(sorted(m.id for m in self.h.hub.sessions[1].members.values()), [self.c.id, self.d.id])
        self.assertEqual(self.h.hub.invitations, {})
        self.assertIsNone(self.a.invitation)
        self.assertIsNone(self.b.invitation)

    def test_decline_cancel_and_expiry_leave_everyone_in_place(self) -> None:
        for reason in ("declined", "cancelled", "expired"):
            with self.subTest(reason):
                self.h.clear()
                invite_id = self.h.invite(self.a, self.b)
                if reason == "declined":
                    self.h.frame(self.b, type="call_decline", invite_id=invite_id)
                elif reason == "cancelled":
                    self.h.frame(self.a, type="call_cancel", invite_id=invite_id)
                else:
                    for step in (10.0, 10.0, 9.9):  # keep the heartbeats alive while time passes
                        self.h.now += step
                        for client in (self.a, self.b, self.c, self.d):
                            self.h.frame(client, type="ping", t=1)
                        self.h.hub.tick()
                    self.assertIn(invite_id, self.h.hub.invitations)
                    self.h.now += 0.1
                    self.h.hub.tick()
                self.assertEqual(self.closed(self.a)["reason"], reason)
                self.assertEqual(self.closed(self.b)["reason"], reason)
                self.assertEqual(self.h.hub.invitations, {})
                self.assert_in_general(self.a, self.b)
                self.assertEqual(self.h.messages(self.a, "session"), [])
                # answering a closed invitation is refused
                self.h.frame(self.b, type="call_accept", invite_id=invite_id)
                self.assertEqual(self.h.last(self.b, "error")["code"], "unknown_invite")
                self.assert_in_general(self.a, self.b)

    def test_only_the_right_party_can_answer_or_cancel(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.a, type="call_accept", invite_id=invite_id)  # caller cannot accept
        self.h.frame(self.b, type="call_cancel", invite_id=invite_id)  # callee cannot cancel
        self.h.frame(self.c, type="call_decline", invite_id=invite_id)  # third party
        self.h.frame(self.b, type="call_accept", invite_id=invite_id + 1)  # wrong id
        for client in (self.a, self.b, self.c):
            self.assertEqual(self.h.last(client, "error")["code"], "unknown_invite")
        self.assertEqual(self.h.messages(self.b, "error")[-2]["code"], "unknown_invite")
        self.assertIn(invite_id, self.h.hub.invitations)
        self.assert_in_general(self.a, self.b)

    def test_invitation_errors(self) -> None:
        self.h.frame(self.a, type="call", user_id=999)
        self.assertEqual(self.h.last(self.a, "error")["code"], "unknown_user")
        self.h.frame(self.a, type="call", user_id=self.a.id)
        self.assertEqual(self.h.last(self.a, "error")["code"], "self_call")
        self.assertEqual(self.h.hub.invitations, {})

    def test_active_group_speaker_can_be_invited(self) -> None:
        self.h.frame(self.b, type="talk_request", session_id=1)
        self.h.invite(self.a, self.b)
        self.assertIs(self.h.hub.sessions[1].speaker, self.b)

    def test_private_decline_cancel_expiry_and_stale_answers(self) -> None:
        sid = self.h.open_call(self.b, self.c)
        for reason in ("declined", "cancelled", "expired"):
            with self.subTest(reason=reason):
                invite_id = self.h.invite(self.a, self.b)
                if reason == "declined":
                    self.h.frame(self.b, type="call_decline", invite_id=invite_id)
                elif reason == "cancelled":
                    self.h.frame(self.a, type="call_cancel", invite_id=invite_id)
                else:
                    self.h.now += 30
                self.h.frame(self.b, type="call_accept", invite_id=invite_id)
                self.assertEqual(self.closed(self.a)["reason"], reason)
                self.assertEqual(self.h.last(self.b, "error")["code"], "unknown_invite")
                self.assertCountEqual(self.h.hub.sessions[sid].members, [self.b.id, self.c.id])
                self.assert_in_general(self.a)

    def test_accept_waits_for_both_floors_and_preserves_unrelated_floor(self) -> None:
        self.h.frame(self.b, type="join", session_id=2)
        self.h.frame(self.d, type="join", session_id=2)
        other = self.h.connect("Eli")
        self.h.frame(other, type="join", session_id=3)
        self.h.frame(self.c, type="talk_request", session_id=1)
        self.h.frame(self.d, type="talk_request", session_id=2)
        first = self.h.last(self.c, "talk_granted")["burst_id"]
        second = self.h.last(self.d, "talk_granted")["burst_id"]
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="call_accept", invite_id=invite_id)
        self.assertEqual(self.h.last(self.b, "invite_waiting")["timeout_ms"], 60_000)
        self.h.frame(self.c, type="talk_release", session_id=1, burst_id=first)
        self.assertEqual((self.a.session.id, self.b.session.id), (1, 2))
        self.h.frame(self.a, type="talk_request", session_id=1)
        self.assertEqual(self.h.last(self.a, "talk_denied")["reason"], "switch_pending")
        self.h.frame(other, type="talk_request", session_id=3)
        self.assertIs(other.session.speaker, other)
        self.h.frame(self.d, type="talk_release", session_id=2, burst_id=second)
        self.assertEqual(self.a.session.kind, "direct")
        self.assertIs(self.a.session, self.b.session)
        self.assertIs(other.session.speaker, other)

    def test_two_private_calls_switch_atomically_and_restore_original_groups(self) -> None:
        self.h.frame(self.b, type="join", session_id=2)
        self.h.frame(self.c, type="join", session_id=3)
        self.h.frame(self.d, type="leave")
        first = self.h.open_call(self.a, self.b)
        second = self.h.open_call(self.c, self.d)
        invite = self.h.invite(self.a, self.c)
        self.h.frame(self.c, type="call_accept", invite_id=invite)
        self.assertNotIn(first, self.h.hub.sessions)
        self.assertNotIn(second, self.h.hub.sessions)
        self.assertIs(self.a.session, self.c.session)
        self.assertEqual(self.b.session.id, 2)
        self.assertIsNone(self.d.session)
        self.assertEqual(self.h.last(self.b, "session")["reason"], "call_ended")
        self.assertEqual(self.h.last(self.d, "session")["reason"], "call_ended")
        self.h.open_call(self.d, self.a)
        self.assertEqual(self.c.session.id, 3)
        self.h.frame(self.a, type="leave")
        self.assert_in_general(self.a)
        self.assertIsNone(self.d.session)

    def test_conflicting_acceptance_and_wait_timeout_do_not_cut_off_a_speaker(self) -> None:
        self.h.hub.config.switch_timeout_ms = 1000
        sid = self.h.open_call(self.a, self.b)
        self.h.frame(self.a, type="talk_request", session_id=sid)
        first = self.h.invite(self.c, self.b)
        second = self.h.invite(self.d, self.a)
        self.h.frame(self.b, type="call_accept", invite_id=first)
        self.h.frame(self.a, type="call_accept", invite_id=second)
        self.assertEqual(self.h.last(self.a, "error")["code"], "switch_pending")
        self.h.now += 1.0
        self.h.hub.tick()
        self.assertEqual(self.closed(self.b)["reason"], "switch_timeout")
        self.assertIs(self.a.session, self.b.session)
        self.assertIs(self.a.session.speaker, self.a)
        self.assertIsNone(self.a.session.switching)
        self.h.frame(self.a, type="call_accept", invite_id=second)
        self.assertEqual(self.h.last(self.a, "invite_waiting")["invite_id"], second)
        self.h.frame(self.d, type="call_cancel", invite_id=second)
        self.assertEqual(self.closed(self.a)["reason"], "cancelled")
        self.assertIsNone(self.a.session.switching)

    def test_displaced_partner_disconnect_invalidates_waiting_switch(self) -> None:
        sid = self.h.open_call(self.a, self.b)
        self.h.frame(self.a, type="talk_request", session_id=sid)
        invite = self.h.invite(self.c, self.b)
        self.h.frame(self.b, type="call_accept", invite_id=invite)
        self.h.hub.drop(self.a)
        self.assertEqual(self.closed(self.c)["reason"], "session_changed")
        self.assert_in_general(self.b, self.c)
        self.assertIsNone(self.c.invitation)

    def test_global_floor_does_not_delay_unrelated_call_switch(self) -> None:
        self.h.hub.config.floor_scope = "global"
        self.h.frame(self.c, type="join", session_id=2)
        self.h.frame(self.c, type="talk_request", session_id=2)
        self.h.open_call(self.a, self.b)
        self.assertIs(self.c.session.speaker, self.c)
        self.assertEqual(self.h.messages(self.b, "invite_waiting"), [])

    def test_one_pending_invitation_per_user(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.c, type="call", user_id=self.b.id)  # Ben is answering Ana
        self.assertEqual(self.h.last(self.c, "error")["code"], "peer_busy")
        self.h.frame(self.c, type="call", user_id=self.a.id)  # Ana is calling Ben
        self.assertEqual(self.h.last(self.c, "error")["code"], "peer_busy")
        self.h.frame(self.a, type="call", user_id=self.c.id)  # Ana must cancel first
        self.assertEqual(self.h.last(self.a, "error")["code"], "invite_pending")
        self.h.frame(self.b, type="call", user_id=self.d.id)  # Ben must answer first
        self.assertEqual(self.h.last(self.b, "error")["code"], "invite_pending")
        self.assertEqual(list(self.h.hub.invitations), [invite_id])
        self.assertEqual(self.h.messages(self.c, "invite") + self.h.messages(self.d, "invite"), [])
        self.h.frame(self.a, type="call", user_id=self.b.id)  # repeated request: same invitation
        self.assertEqual(self.h.last(self.a, "invite")["invite_id"], invite_id)
        self.assertEqual(list(self.h.hub.invitations), [invite_id])

    def test_crossed_invitation_requires_explicit_accept(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="call", user_id=self.a.id)
        self.assertEqual(self.h.last(self.b, "invite")["invite_id"], invite_id)
        self.assert_in_general(self.a, self.b)
        self.assertEqual(list(self.h.hub.invitations), [invite_id])
        self.h.frame(self.b, type="call_accept", invite_id=invite_id)
        self.assertEqual(self.closed(self.a)["reason"], "accepted")
        self.assertEqual(self.closed(self.b)["invite_id"], invite_id)
        self.assertIs(self.a.session, self.b.session)
        self.assertEqual(self.a.session.kind, "direct")
        self.assertEqual(self.h.hub.stats["direct_sessions"], 1)

    def test_entering_lobby_closes_incoming_invitation_before_next_call(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="leave")
        self.assertIsNone(self.b.session)
        for client in (self.a, self.b):
            self.assertEqual((self.closed(client)["invite_id"], self.closed(client)["reason"]),
                             (invite_id, "callee_idle"))
            self.assertIsNone(client.invitation)
        self.assertNotIn(invite_id, self.h.hub.invitations)
        self.h.clear()
        self.h.frame(self.a, type="call", user_id=self.b.id)
        self.assertEqual(self.b.session.kind, "direct")
        self.assertEqual(self.h.messages(self.a, "invite") + self.h.messages(self.b, "invite"), [])

    def test_invitation_stays_pending_when_receiver_switches_groups(self) -> None:
        invite_id = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="join", session_id=2)
        self.assertEqual(self.b.session.id, 2)
        self.assertEqual(self.h.messages(self.b, "invite_closed"), [])
        self.assertIn(invite_id, self.h.hub.invitations)
        self.h.frame(self.b, type="call_decline", invite_id=invite_id)
        self.assertEqual(self.closed(self.a)["reason"], "declined")

    def test_disconnect_closes_pending_invitation(self) -> None:
        for leaver in ("caller", "callee"):
            with self.subTest(leaver):
                caller, callee = (self.a, self.b) if leaver == "caller" else (self.c, self.d)
                self.h.invite(caller, callee)
                gone, other = (caller, callee) if leaver == "caller" else (callee, caller)
                self.h.hub.drop(gone)
                self.assertEqual(self.closed(other)["reason"], "disconnected")
                self.assertIsNone(other.invitation)
                self.assertEqual(self.h.hub.invitations, {})
                self.assert_in_general(other)

    def test_new_invitation_after_previous_one_closed(self) -> None:
        first = self.h.invite(self.a, self.b)
        self.h.frame(self.b, type="call_decline", invite_id=first)
        second = self.h.invite(self.a, self.c)
        self.assertNotEqual(first, second)
        self.h.frame(self.c, type="call_accept", invite_id=second)
        self.assertEqual(sorted(self.a.session.members), sorted([self.a.id, self.c.id]))


class PrimitiveTests(unittest.TestCase):
    def test_replay_window(self) -> None:
        w = ReplayWindow(4)
        self.assertEqual([w.accept(s) for s in (10, 10, 9, 12, 8, 7, 13, 30, 26, 27)],
                         [True, False, True, True, False, False, True, True, False, True])

    def test_token_bucket(self) -> None:
        bucket = TokenBucket(rate=10, capacity=2, now=0.0)
        self.assertEqual([bucket.take(0.0) for _ in range(3)], [True, True, False])
        self.assertTrue(bucket.take(0.1))
        self.assertFalse(bucket.take(0.1))


if __name__ == "__main__":
    unittest.main()

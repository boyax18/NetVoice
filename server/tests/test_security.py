"""Security tests over real loopback sockets (ENC-04, ENC-06 to ENC-09, ENC-15). Evidence label: [auto].

The server, the simulated clients and the attacker are processes on this computer; every certificate and key is
disposable (``support.PKI``). These tests show that specific attacks are rejected. They do not prove that the
system is secure.
"""

from __future__ import annotations

import random
import socket
import ssl
import struct
import threading
import time
import unittest
import warnings
from typing import Any, Callable
from unittest.mock import patch

import support
from netvoice.protocol import (
    LEGACY_PROTOCOL_VERSION,
    MAX_CLIENT_FRAME,
    MAX_SERVER_FRAME,
    PROTOCOL_VERSION,
    CHALLENGE_INNER,
    PT_AUDIO,
    PT_CHALLENGE,
    PT_REGISTER,
    PT_RESPONSE,
    UDP_MAGIC,
    UDP_VERSION,
    FrameDecoder,
    encode_audio_inner,
    encode_frame,
    parse_body,
)
from netvoice.simclient import SimClient, client_context, tone_frames
from netvoice.voicecrypto import KeyMaterial, SendKey

PKI = support.PKI
HOST = "127.0.0.1"


def wait_for(predicate: Callable[[], bool], timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def read_plain(sock: socket.socket, timeout: float = 3.0) -> tuple[list[dict[str, Any]], bool]:
    """Read cleartext frames until the server closes. Returns (messages, closed)."""
    sock.settimeout(timeout)
    decoder = FrameDecoder(MAX_SERVER_FRAME)
    messages: list[dict[str, Any]] = []
    try:
        while data := sock.recv(65536):
            messages.extend(parse_body(body) for body in decoder.feed(data))
    except TimeoutError:
        return messages, False
    except ConnectionError:
        pass
    return messages, True


def flip(data: bytes, index: int) -> bytes:
    changed = bytearray(data)
    changed[index] ^= 0x01
    return bytes(changed)


def packet_number(data: bytes) -> int:
    return int.from_bytes(data[8:16], "big")


def open_challenge(client: SimClient, data: bytes) -> tuple[int, bytes]:
    """Open a CHALLENGE with ``client``'s downlink key, as the phone would on its new socket."""
    assert data[3] == PT_CHALLENGE
    with client._key_lock:
        inner = client.down_keys[int.from_bytes(data[4:8], "big")].open(data, packet_number(data))
    return CHALLENGE_INNER.unpack(inner)


def with_header(data: bytes, key_id: int | None = None, number: int | None = None) -> bytes:
    """Rewrite the cleartext key id or packet number of a sealed datagram (its tag is left unchanged)."""
    head = bytearray(data[:16])
    if key_id is not None:
        struct.pack_into(">I", head, 4, key_id)
    if number is not None:
        struct.pack_into(">Q", head, 8, number)
    return bytes(head) + data[16:]


class RecordClient:
    """A TLS client that exposes its encrypted records, so a test can play an attacker on the path."""

    def __init__(self, port: int, ca: Any = None) -> None:
        self.sock = socket.create_connection((HOST, port), timeout=3)
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = client_context(ca or PKI.ca).wrap_bio(self.incoming, self.outgoing, server_hostname=HOST)
        self.decoder = FrameDecoder(MAX_SERVER_FRAME)
        while True:
            try:
                self.tls.do_handshake()
                break
            except ssl.SSLWantReadError:
                self.sock.sendall(self.outgoing.read())
                data = self.sock.recv(65536)
                if not data:
                    raise ConnectionError("closed during the TLS handshake")
                self.incoming.write(data)
        self.sock.sendall(self.outgoing.read())

    def records(self, message: dict[str, Any]) -> bytes:
        """Encrypt one control message and return the TLS records instead of sending them."""
        self.tls.write(encode_frame(message, MAX_CLIENT_FRAME))
        return self.outgoing.read()

    def read(self, timeout: float = 3.0) -> tuple[list[dict[str, Any]], bool]:
        """Decrypt server messages until the connection closes or ``timeout`` passes. Returns (messages, closed)."""
        messages: list[dict[str, Any]] = []
        self.sock.settimeout(timeout)
        while True:
            try:
                while plain := self.tls.read(65536):
                    messages.extend(parse_body(body) for body in self.decoder.feed(plain))
                return messages, True
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLError:
                return messages, True  # close_notify or an alert
            try:
                data = self.sock.recv(65536)
            except TimeoutError:
                return messages, False
            except ConnectionError:
                return messages, True
            if not data:
                return messages, True
            self.incoming.write(data)

    def close(self) -> None:
        self.sock.close()


class ServerCase(unittest.TestCase):
    hub_config: dict[str, Any] = {"max_talk_ms": 60000}

    def setUp(self) -> None:
        self.server = support.ServerThread(**self.hub_config)
        self.server.__enter__()
        self.clients: list[SimClient] = []
        self.sockets: list[Any] = []

    def tearDown(self) -> None:
        for client in self.clients:
            client.close(graceful=False)
        for sock in self.sockets:
            sock.close()
        self.server.stop()

    def client(self, name: str | None = None, udp: bool = True, **options: Any) -> SimClient:
        c = self.server.client(**options)
        self.clients.append(c)
        if name is not None:
            reply = c.hello(name)
            self.assertEqual(reply["type"], "welcome", reply)
            if udp:
                self.assertTrue(c.register_udp())
        return c

    def udp_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sockets.append(sock)
        return sock

    def stat(self, name: str) -> int:
        return self.server.stats.get(name, 0)

    def wait_stat(self, name: str, value: int) -> None:
        self.assertTrue(wait_for(lambda: self.stat(name) == value), f"{name}={self.stat(name)}, expected {value}")

    def endpoint(self, client: SimClient) -> Any:
        return self.server.call(lambda: self.server.server.hub.clients[client.client_id].udp_addr)


# ---------------------------------------------------------------------------------------------------------- TLS
class TlsTests(ServerCase):
    def test_tls13_by_default_and_tls12_only_with_ecdhe_aead(self) -> None:
        modern = self.client("Ana", udp=False)
        self.assertEqual(modern.tls_version, "TLSv1.3")
        self.assertIn(modern.sock.cipher()[0],
                      {"TLS_AES_256_GCM_SHA384", "TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256"})
        self.assertIsNone(modern.sock.compression())
        self.assertFalse(modern.sock.session.has_ticket)  # no TLS 1.3 session tickets are issued
        older = self.client("Ben", udp=False, context=client_context(PKI.ca, ssl.TLSVersion.TLSv1_2))
        self.assertEqual(older.tls_version, "TLSv1.2")
        cipher = older.sock.cipher()[0]
        self.assertTrue(cipher.startswith("ECDHE-ECDSA-") and ("GCM" in cipher or "CHACHA20" in cipher), cipher)

    def test_tls13_never_resumes_and_tls12_resumption_gets_fresh_voice_keys(self) -> None:
        for version, can_resume in ((ssl.TLSVersion.TLSv1_3, False), (ssl.TLSVersion.TLSv1_2, True)):
            with self.subTest(version.name):
                context = client_context(PKI.ca, version)
                first = self.client(f"R{version.name[-1]}", udp=False, context=context)
                second = self.client(udp=False, context=context, session=first.sock.session)
                self.assertEqual(second.sock.session_reused, can_resume)
                reply = second.hello(f"S{version.name[-1]}")
                self.assertNotEqual(reply["voice"]["up"]["key"], first.welcome["voice"]["up"]["key"])
                self.assertNotEqual(reply["session_token"], first.welcome["session_token"])

    def test_server_impersonation_rejected_before_any_message(self) -> None:
        self.server.stop()
        cases = {
            "other CA": (PKI.untrusted, "unable to get local issuer certificate"),
            "other address": (PKI.wrong_ip, "IP address mismatch"),
            "expired": (PKI.expired, "certificate has expired"),
            "not yet valid": (PKI.not_yet_valid, "certificate is not yet valid"),
            "client certificate": (PKI.client_auth_only, "unsuitable certificate purpose"),
        }
        for name, (pair, reason) in cases.items():
            with self.subTest(name), support.ServerThread(tls=pair) as impostor:
                with self.assertRaises(ssl.SSLCertVerificationError) as caught:
                    impostor.client()
                self.assertIn(reason, caught.exception.verify_message)
                self.assertTrue(wait_for(lambda: impostor.stats.get("tls_handshake_failed") == 1))
                self.assertNotIn("clients_accepted", impostor.stats)

    def test_client_with_another_trust_anchor_rejects_the_real_server(self) -> None:
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.client(ca_file=PKI.other_ca)
        with self.assertRaises(ssl.SSLCertVerificationError):
            # The NetVoice CA is private: an operating-system trust store does not contain it.
            self.client(context=ssl.create_default_context())
        with self.assertRaisesRegex(ValueError, "no plaintext mode"):
            SimClient(HOST, self.server.tcp_port)
        self.assertNotIn("clients_accepted", self.server.stats)

    def test_old_tls_versions_and_weak_suites_refused(self) -> None:
        old = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        old.load_verify_locations(PKI.ca)
        old.set_ciphers("ALL:@SECLEVEL=0")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)  # the deprecation is the point of the test
            old.minimum_version = ssl.TLSVersion.TLSv1
            old.maximum_version = ssl.TLSVersion.TLSv1_1
        weak = client_context(PKI.ca, ssl.TLSVersion.TLSv1_2)
        weak.set_ciphers("ECDHE-ECDSA-AES128-SHA:ECDHE-ECDSA-AES256-SHA:AES128-SHA:AES128-GCM-SHA256")
        for name, context in (("TLS 1.0-1.1", old), ("TLS 1.2 without ECDHE+AEAD", weak)):
            with self.subTest(name), self.assertRaises(ssl.SSLError):
                self.client(context=context)
        self.wait_stat("tls_handshake_failed", 2)
        self.assertNotIn("clients_accepted", self.server.stats)

    def test_plaintext_and_old_protocols_refused(self) -> None:
        legacy = socket.create_connection((HOST, self.server.tcp_port), timeout=3)
        self.sockets.append(legacy)
        hello = encode_frame({"type": "hello", "protocol": LEGACY_PROTOCOL_VERSION, "username": "Old"})
        legacy.sendall(hello + hello)  # unread input must not destroy the answer
        messages, closed = read_plain(legacy)
        self.assertTrue(closed)
        self.assertEqual([(m["type"], m["code"], m["fatal"]) for m in messages],
                         [("error", "unsupported_protocol", True)])
        self.assertIn("1.5.0", messages[0]["message"])

        http = socket.create_connection((HOST, self.server.tcp_port), timeout=3)
        self.sockets.append(http)
        http.sendall(b"GET / HTTP/1.1\r\nHost: netvoice\r\n\r\n")
        self.assertEqual(read_plain(http), ([], True))

        for protocol in (LEGACY_PROTOCOL_VERSION, PROTOCOL_VERSION + 1):
            with self.subTest(protocol=protocol):
                c = self.client()
                reply = c.hello("Ana", protocol=protocol)
                self.assertEqual((reply["type"], reply["code"], reply["fatal"]), ("error", "unsupported_protocol", True))
                self.assertTrue(c.closed.wait(2))
        stats = self.server.stats
        self.assertEqual((stats.get("legacy_protocol_rejected"), stats.get("tcp_not_tls")), (1, 1))
        self.assertNotIn("clients_accepted", stats)

    def test_modified_replayed_and_injected_tls_records_end_the_connection(self) -> None:
        hello = {"type": "hello", "protocol": PROTOCOL_VERSION, "username": "Ana"}
        tampered = RecordClient(self.server.tcp_port)
        self.sockets.append(tampered)
        tampered.sock.sendall(flip(tampered.records(hello), -1))
        self.assertEqual(tampered.read(), ([], True))
        self.wait_stat("hello_failed", 1)
        self.assertNotIn("clients_accepted", self.server.stats)

        victim = RecordClient(self.server.tcp_port)
        self.sockets.append(victim)
        victim.sock.sendall(victim.records(hello))
        messages, closed = victim.read(0.5)
        self.assertEqual(messages[0]["type"], "welcome")
        ping = victim.records({"type": "ping", "t": 1})
        victim.sock.sendall(ping)
        victim.sock.sendall(ping)  # a captured record sent again
        messages, closed = victim.read()
        self.assertTrue(closed)
        self.assertEqual([m["type"] for m in messages if m["type"] == "pong"], ["pong"])
        self.wait_stat("control_failed", 1)

        other = RecordClient(self.server.tcp_port)
        self.sockets.append(other)
        intruder = RecordClient(self.server.tcp_port)
        self.sockets.append(intruder)
        other.sock.sendall(other.records({**hello, "username": "Ben"}))
        self.assertEqual(other.read(0.5)[0][0]["type"], "welcome")
        other.sock.sendall(intruder.records({"type": "leave"}))  # a record from another TLS connection
        self.assertTrue(other.read()[1])
        self.wait_stat("control_failed", 2)
        self.assertTrue(wait_for(lambda: self.server.call(lambda: len(self.server.server.hub.clients)) == 0))


# ---------------------------------------------------------------------------------------------------------- UDP
class UdpTests(ServerCase):
    def speaking_pair(self) -> tuple[SimClient, SimClient, int]:
        a, b = self.client("Ana"), self.client("Ben")
        a.join(1)
        b.join(1)
        grant = a.request_talk(1)
        self.assertEqual(grant["type"], "talk_granted")
        return a, b, grant["burst_id"]

    def test_modified_datagrams_rejected_without_burning_packet_numbers(self) -> None:
        a, b, burst = self.speaking_pair()
        genuine = a.seal(PT_AUDIO, encode_audio_inner(a.client_id, 1, burst, 0, bytes(640)))
        number = packet_number(genuine)
        guessed = SendKey(KeyMaterial.generate(a.up_key.key_id))  # right key id and packet number, wrong key
        guessed.next_packet_number = number
        forgeries = {
            "ciphertext": (flip(genuine, 20), "udp_auth_failed"),
            "tag": (flip(genuine, -1), "udp_auth_failed"),
            "packet number": (with_header(genuine, number=number + 1000), "udp_auth_failed"),
            "key id of another client": (with_header(genuine, key_id=b.up_key.key_id, number=number + 2000),
                                         "udp_auth_failed"),
            "wrong key": (guessed.seal(PT_AUDIO, encode_audio_inner(a.client_id, 1, burst, 0, bytes(640))),
                          "udp_auth_failed"),
            "unknown key id": (with_header(genuine, key_id=0xFFFFFFFE), "udp_unknown_key"),
            "version": (genuine[:2] + b"\x01" + genuine[3:], "udp_invalid_bad_version"),
            "magic": (b"NW" + genuine[2:], "udp_invalid_bad_magic"),
            "type": (genuine[:3] + bytes([PT_REGISTER]) + genuine[4:], "udp_invalid_bad_length"),
            "truncated": (genuine[:-1], "udp_invalid_bad_length"),
            "extended": (genuine + b"\x00", "udp_invalid_bad_length"),
        }
        expected: dict[str, int] = {}
        for name, (data, reason) in forgeries.items():
            a.sendto(data)  # from Ana's registered endpoint: only the cryptography can reject these
            expected[reason] = expected.get(reason, 0) + 1
        for reason, count in expected.items():
            self.wait_stat(reason, count)
        self.assertIsNone(b.recv_audio(0.2))
        self.assertNotIn("audio_forwarded", self.server.stats)
        a.sendto(genuine)  # failed forgeries did not consume its packet number
        packet = b.recv_audio()
        self.assertEqual((packet.client_id, packet.sequence), (a.client_id, 0))
        self.assertEqual(b.udp_rejected, 0)

    def test_replays_rejected_and_reordering_tolerated(self) -> None:
        a, b, burst = self.speaking_pair()
        sealed = [a.seal(PT_AUDIO, encode_audio_inner(a.client_id, 1, burst, seq, bytes(640))) for seq in range(4)]
        for index in (1, 0, 3, 2):  # reordered on the network
            a.sendto(sealed[index])
        got = [b.recv_audio() for _ in range(4)]
        self.assertEqual(sorted(p.sequence for p in got if p), [0, 1, 2, 3])
        for data in sealed:
            a.sendto(data)  # duplicates and replays
        self.wait_stat("udp_replay", 4)
        self.assertIsNone(b.recv_audio(0.2))
        registers = [a.seal(PT_REGISTER, b"") for _ in range(130)]
        a.sendto(registers[-1])
        a.sendto(registers[0])  # never seen, but older than the 128-packet window
        self.wait_stat("udp_replay", 5)

    def test_endpoint_cannot_be_moved_without_the_key(self) -> None:
        a = self.client("Ana")
        eve = self.client("Eve")
        home = self.endpoint(a)
        attacker = self.udp_socket()
        heard = a.seal(PT_REGISTER, b"")
        a.sendto(heard)
        while a._acks.get(timeout=2) != packet_number(heard):  # the server has seen the original
            pass
        attacker.sendto(heard, a.udp_address)  # replay of an observed REGISTER from another address
        attacker.sendto(flip(a.seal(PT_REGISTER, b""), -2), a.udp_address)  # forged tag
        eve.sendto(eve.seal(PT_REGISTER, b""))  # a valid REGISTER moves only its own sender
        self.wait_stat("udp_replay", 1)
        self.wait_stat("udp_auth_failed", 1)
        self.assertEqual(self.endpoint(a), home)
        moved = self.udp_socket()  # Ana's own new socket, as after a Wi-Fi roam or NAT rebinding
        moved.bind((HOST, 0))
        moved.settimeout(2)
        a.answer_challenges = False  # the old address no longer answers
        moved.sendto(a.seal(PT_REGISTER, b""), a.udp_address)
        self.assertFalse(wait_for(lambda: self.endpoint(a) == moved.getsockname(), 0.3))  # not before the answer
        echoed, value = open_challenge(a, moved.recvfrom(2048)[0])
        moved.sendto(a.seal(PT_RESPONSE, value), a.udp_address)
        self.assertTrue(wait_for(lambda: self.endpoint(a) == moved.getsockname()))

    def test_copied_register_cannot_redirect_voice(self) -> None:
        """S-UDP-10: a copy of a fresh REGISTER that reaches the server first from another address."""
        a, b = self.client("Ana"), self.client("Ben")
        for member in (a, b):
            member.join(1)
        home = self.endpoint(b)
        copier = self.udp_socket()
        copier.settimeout(1)
        fresh = b.seal(PT_REGISTER, b"")
        copier.sendto(fresh, b.udp_address)  # the copy wins the race
        b.sendto(fresh)  # the original arrives second
        self.wait_stat("udp_endpoint_kept", 1)  # Ben answered the probe at his validated endpoint
        self.assertEqual(self.endpoint(b), home)
        data, _ = copier.recvfrom(2048)
        self.assertEqual((len(data), data[3]), (56, PT_CHALLENGE))  # all the copier gets: a challenge it cannot open
        a.talk(1, tone_frames(0.2))
        self.assertEqual(len(b.collect_audio(0.5)), 10)  # voice still reaches Ben
        copier.settimeout(0.3)
        with self.assertRaises(TimeoutError):
            copier.recvfrom(2048)  # and none of it went to the copier
        self.assertEqual(self.stat("udp_replay"), 1)

    def test_cross_session_injection_rejected(self) -> None:
        a, b, c, d = (self.client(name) for name in ("Ana", "Ben", "Cy", "Dee"))
        for member, group in ((a, 1), (b, 1), (c, 2), (d, 2)):
            member.join(group)
        burst1 = a.request_talk(1)["burst_id"]
        burst2 = c.request_talk(2)["burst_id"]
        c.send_audio(1, burst1, 0)  # Cy's key, the General session
        c.send_audio(2, burst2, 0, client_id=a.client_id)  # Cy's key, Ana's identity
        d.send_audio(2, burst2, 1)  # a listener's key, the speaker's session
        self.wait_stat("audio_drop_wrong_session", 1)
        self.wait_stat("audio_drop_wrong_sender", 1)
        self.wait_stat("audio_drop_not_speaker", 1)
        self.assertIsNone(b.recv_audio(0.2))
        a.send_audio(1, burst1, 0)
        c.send_audio(2, burst2, 1)
        self.assertEqual((b.recv_audio().session_id, d.recv_audio().session_id), (1, 2))
        self.assertIsNone(b.recv_audio(0.2))
        self.assertIsNone(d.recv_audio(0.1))
        self.assertEqual([x.udp_rejected for x in (a, b, c, d)], [0, 0, 0, 0])

    def test_malformed_datagrams_do_not_disturb_the_server(self) -> None:
        a, b, burst = self.speaking_pair()
        rng = random.Random(150)
        fuzzer = self.udp_socket()
        with self.assertNoLogs(level="ERROR"):
            for index in range(1500):
                size = rng.choice((0, 1, 15, 16, 31, 32, 33, 40, 685, 686, 687, 1400, rng.randrange(1472)))
                data = bytearray(rng.randbytes(size))
                if size >= 16 and index % 2 == 0:  # plausible header: valid magic, version and Ana's key id
                    struct.pack_into(">HBBI", data, 0, UDP_MAGIC, UDP_VERSION, rng.choice((1, 2, 3, 9)),
                                     a.up_key.key_id)
                fuzzer.sendto(bytes(data), a.udp_address)
                if index % 25 == 24:
                    time.sleep(0.005)  # stay within the loopback receive buffer
            a.send_audio(1, burst, 0)
            self.assertEqual(b.recv_audio().client_id, a.client_id)
        stats = self.server.stats
        rejected = sum(count for name, count in stats.items() if name.startswith("udp_") and name != "udp_registered")
        self.assertGreater(rejected, 1000)
        self.assertEqual(stats["udp_registered"], 2)  # Ana and Ben; no fuzzed datagram moved an endpoint
        self.assertEqual(stats["audio_accepted"], 1)


# -------------------------------------------------------------------------------------------- key lifecycle
class KeyLifecycleTests(ServerCase):
    def test_every_connection_gets_unique_keys(self) -> None:
        clients = [self.client(f"U{i}", udp=False) for i in range(12)]
        materials = [c.welcome["voice"][d] for c in clients for d in ("up", "down")]
        for field in ("key_id", "key", "iv"):
            self.assertEqual(len({m[field] for m in materials}), len(materials), field)
        self.assertEqual({c.welcome["voice"]["cipher"] for c in clients}, {"AES-256-GCM"})

    def test_reconnect_replaces_keys_and_requires_a_new_registration(self) -> None:
        a = self.client("Ana")
        late = a.seal(PT_REGISTER, b"")  # still in flight when the connection is replaced
        resumed = self.client()
        welcome = resumed.hello("Ana", resume_token=a.welcome["session_token"])
        self.assertEqual(welcome["type"], "welcome")
        self.assertEqual(a.expect("bye")["reason"], "replaced")
        for direction in ("up", "down"):
            self.assertNotEqual(welcome["voice"][direction], a.welcome["voice"][direction])
        a.sendto(late)
        self.wait_stat("udp_unknown_key", 1)
        resumed.join(1)
        self.assertEqual(resumed.request_talk(1)["reason"], "udp_not_registered")
        self.assertTrue(resumed.register_udp())
        self.assertEqual(resumed.request_talk(1)["type"], "talk_granted")

    def test_session_end_invalidates_keys(self) -> None:
        a = self.client("Ana")
        self.client("Ben")
        key = a.up_key
        a.close()  # graceful bye
        self.assertTrue(wait_for(lambda: self.server.call(lambda: len(self.server.server.hub.clients)) == 1))
        stray = self.udp_socket()
        stray.sendto(key.seal(PT_REGISTER, b""), a.udp_address)
        self.wait_stat("udp_unknown_key", 1)


class RekeyTests(ServerCase):
    hub_config = {"max_talk_ms": 60000, "rekey_after_packets": 16, "key_grace_ms": 300}

    def test_rekeying_keeps_audio_flowing_and_retires_old_keys(self) -> None:
        a, b = self.client("Ana"), self.client("Ben")
        a.join(1)
        b.join(1)
        first_up = a.up_key
        frames = tone_frames(1.0)
        a.talk(1, frames)
        got = b.collect_audio(1.0)
        self.assertEqual([p.sequence for p, _ in got], list(range(len(frames))))
        self.assertEqual(got[7][0].payload, frames[7])
        self.assertGreaterEqual(a.epoch, 2)
        self.assertGreaterEqual(b.epoch, 2)
        self.assertEqual((a.udp_rejected, b.udp_rejected), (0, 0))
        stats = self.server.stats
        self.assertGreaterEqual(stats["voice_rekeyed"], 4)
        for absent in ("voice_keys_ack_stale", "udp_unknown_key", "udp_replay", "udp_auth_failed"):
            self.assertNotIn(absent, stats)
        time.sleep(0.8)  # grace period plus one server tick
        a.sendto(first_up.seal(PT_REGISTER, b""))
        self.wait_stat("udp_unknown_key", 1)


class KeyLimitTests(ServerCase):
    hub_config = {"max_talk_ms": 60000, "rekey_after_packets": 8, "packet_limit": 16}

    def test_listener_that_never_rekeys_is_disconnected_at_the_limit(self) -> None:
        a, b = self.client("Ana"), self.client("Ben")
        b._rekey = lambda message: None  # ignores voice_keys
        a.join(1)
        b.join(1)
        a.talk(1, tone_frames(0.6))
        self.assertEqual(b.expect("bye")["reason"], "protocol_error")
        self.assertEqual(self.stat("udp_send_key_exhausted"), 1)
        self.assertLessEqual(b.audio.qsize(), 15)
        self.assertEqual(b.epoch, 0)

    def test_speaker_that_never_rekeys_is_cut_off_at_the_limit(self) -> None:
        a, b = self.client("Ana"), self.client("Ben")
        a._rekey = lambda message: None
        a.join(1)
        b.join(1)
        a.talk(1, tone_frames(0.6))
        self.assertTrue(wait_for(lambda: self.stat("udp_key_exhausted") >= 1))
        self.assertLess(len(b.collect_audio(0.3)), 30)


# --------------------------------------------------------------------------------------- availability, logging
class ResilienceTests(ServerCase):
    hub_config = {"max_talk_ms": 60000, "max_clients": 4}

    def test_unfinished_handshakes_are_bounded_and_expire(self) -> None:
        with patch("netvoice.server.TLS_HANDSHAKE_TIMEOUT_S", 1.0), patch("netvoice.server.HELLO_TIMEOUT_S", 1.0):
            idle = [socket.create_connection((HOST, self.server.tcp_port)) for _ in range(19)]
            self.sockets.extend(idle)
            silent = RecordClient(self.server.tcp_port)  # finishes TLS, never says hello
            self.sockets.append(silent)
            self.assertTrue(wait_for(lambda: self.server.call(lambda: self.server.server._pending) == 20))
            with self.assertLogs("netvoice.server", level="WARNING") as logs:
                extra = socket.create_connection((HOST, self.server.tcp_port))
                self.sockets.append(extra)
                self.assertEqual(read_plain(extra), ([], True))
                self.wait_stat("connections_refused_busy", 1)
            self.assertIn("too many connections", logs.output[0])
            for sock in idle:
                self.assertEqual(read_plain(sock), ([], True))
            self.assertTrue(silent.read()[1])
        self.assertEqual(self.stat("tls_handshake_timeouts"), 19)
        self.assertEqual(self.stat("hello_timeouts"), 1)
        self.assertEqual(self.client("Ana", udp=False).welcome["type"], "welcome")



class ConcurrentSessionTests(ServerCase):
    def test_concurrent_tls_handshakes(self) -> None:
        replies: list[str] = []

        def connect(index: int) -> None:
            c = self.server.client()
            self.clients.append(c)
            replies.append(c.hello(f"P{index}")["type"])

        threads = [threading.Thread(target=connect, args=(i,)) for i in range(32)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(replies.count("welcome"), 32)
        self.assertEqual(self.stat("clients_accepted"), 32)

    def test_simultaneous_group_and_private_sessions_stay_isolated(self) -> None:
        a, b, c, d, e, f = (self.client(n) for n in ("Ana", "Ben", "Cy", "Dee", "Eve", "Fay"))
        for member, group in ((a, 1), (b, 1), (c, 2), (d, 2)):
            member.join(group)
        e.send({"type": "call", "user_id": f.client_id})
        private = e.expect("session", lambda m: m["reason"] == "call")["session"]["id"]
        pcm = {speaker: bytes([index + 1]) * 640 for index, speaker in enumerate((a, c, e))}
        talks = [(a, 1), (c, 2), (e, private)]
        threads = [threading.Thread(target=s.talk, args=(sid, [pcm[s]] * 10)) for s, sid in talks]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        for listener, speaker, sid in ((b, a, 1), (d, c, 2), (f, e, private)):
            got = listener.collect_audio(0.5)
            self.assertEqual([p.sequence for p, _ in got], list(range(10)))
            self.assertTrue(all(p.client_id == speaker.client_id and p.session_id == sid and p.payload == pcm[speaker]
                                for p, _ in got))
        self.assertEqual([x.udp_rejected for x in (a, b, c, d, e, f)], [0] * 6)
        self.assertEqual(self.stat("audio_forwarded"), 30)


class SecretLoggingTests(unittest.TestCase):
    def test_session_secrets_are_never_logged(self) -> None:
        with self.assertLogs("netvoice", level="DEBUG") as logs:
            with support.ServerThread(max_talk_ms=60000, rekey_after_packets=8) as server:
                a, b = server.client(), server.client()
                try:
                    for c, name in ((a, "Ana"), (b, "Ben")):
                        self.assertEqual(c.hello(name)["type"], "welcome")
                        self.assertTrue(c.register_udp())
                        c.join(1)
                    a.talk(1, tone_frames(0.4))
                    self.assertEqual(len(b.collect_audio(0.6)), 20)
                    secrets: set[str] = set()
                    for c in (a, b):
                        with c._cond:
                            voices = [m["voice"] for m in c._inbox if m["type"] == "voice_keys"]
                        voices.append(c.welcome["voice"])
                        secrets.add(c.welcome["session_token"])
                        for voice in voices:
                            for direction in ("up", "down"):
                                material = KeyMaterial.parse(voice[direction])
                                secrets.update({voice[direction]["key"], voice[direction]["iv"],
                                                material.key.hex(), material.iv.hex()})
                    self.assertGreater(len(secrets), 10)
                finally:
                    a.close()
                    b.close()
        text = "\n".join(logs.output)
        self.assertIn("TLSv1.3", text)
        for secret in secrets:
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()

import json
import unittest

import support  # noqa: F401  (adds the server directory to sys.path)
from netvoice.protocol import (
    DATAGRAM_SIZES,
    MAX_CLIENT_FRAME,
    PT_AUDIO,
    PT_REGISTER,
    FrameDecoder,
    FrameError,
    MessageError,
    PacketError,
    decode_audio_inner,
    decode_header,
    encode_audio_inner,
    encode_frame,
    normalize_username,
    parse_body,
    validate_client_message,
)
from netvoice.voicecrypto import (
    KeyMaterial,
    PacketWindow,
    ReceiveKey,
    SendKey,
    make_nonce,
)

VECTORS = support.VECTORS
AEAD = VECTORS["aead"]


def vector_material() -> KeyMaterial:
    return KeyMaterial(AEAD["key_id"], bytes.fromhex(AEAD["key_hex"]), bytes.fromhex(AEAD["iv_hex"]))


class UdpVectorTests(unittest.TestCase):
    """Protocol-2 datagrams: layout, AES-256-GCM, nonce construction (cross-checked by the Android tests)."""

    def test_sizes(self) -> None:
        sizes = VECTORS["sizes"]
        self.assertEqual(DATAGRAM_SIZES, {1: sizes["register"], 2: sizes["register_ack"], 3: sizes["audio"],
                                          4: sizes["challenge"], 5: sizes["response"]})

    def test_nonces(self) -> None:
        iv = bytes.fromhex(AEAD["iv_hex"])
        for vector in AEAD["nonces"]:
            with self.subTest(vector["packet_number"]):
                self.assertEqual(make_nonce(iv, vector["packet_number"]).hex(), vector["nonce_hex"])

    def test_valid_vectors_open_and_seal_exactly(self) -> None:
        for vector in AEAD["valid"]:
            with self.subTest(vector["name"]):
                data = bytes.fromhex(vector["hex"])
                header = decode_header(data)
                self.assertEqual((header.type, header.key_id, header.packet_number),
                                 (vector["type"], AEAD["key_id"], vector["packet_number"]))
                inner = ReceiveKey(vector_material()).open(data, header.packet_number)
                self.assertEqual(inner.hex(), vector["inner_hex"])
                if header.type == PT_AUDIO:
                    packet = decode_audio_inner(inner)
                    self.assertEqual((packet.client_id, packet.session_id, packet.burst_id, packet.sequence),
                                     (vector["client_id"], vector["session_id"], vector["burst_id"],
                                      vector["sequence"]))
                sender = SendKey(vector_material())
                sender.next_packet_number = vector["packet_number"]
                self.assertEqual(sender.seal(header.type, inner), data)

    def test_unauthentic_vectors_are_rejected(self) -> None:
        for vector in AEAD["unauthentic"]:
            with self.subTest(vector["name"]):
                data = bytes.fromhex(vector["hex"])
                header = decode_header(data)  # the layout is valid; only authentication fails
                with self.assertRaises(PacketError) as ctx:
                    ReceiveKey(vector_material()).open(data, header.packet_number)
                self.assertEqual(ctx.exception.reason, "auth_failed")

    def test_invalid_vectors_are_rejected_with_reason(self) -> None:
        for vector in VECTORS["udp_invalid"]:
            with self.subTest(vector["name"]):
                with self.assertRaises(PacketError) as ctx:
                    decode_header(bytes.fromhex(vector["hex"]))
                self.assertEqual(ctx.exception.reason, vector["reason"])

    def test_audio_inner_layout(self) -> None:
        inner = encode_audio_inner(7, 1, 42, 3, bytes(640))
        self.assertEqual(len(inner), 654)
        with self.assertRaises(ValueError):
            encode_audio_inner(7, 1, 42, 3, bytes(639))
        with self.assertRaises(PacketError):
            decode_audio_inner(inner[:-1])


class VoiceCryptoTests(unittest.TestCase):
    """ENC-07/ENC-08: nonce uniqueness, replay protection, key limits."""

    def test_packet_numbers_never_repeat_and_nonces_are_unique(self) -> None:
        material = KeyMaterial.generate(5)
        sender = SendKey(material)
        headers = [decode_header(sender.seal(PT_REGISTER, b"")) for _ in range(1000)]
        numbers = [h.packet_number for h in headers]
        self.assertEqual(numbers, list(range(1000)))
        self.assertEqual(len({make_nonce(material.iv, n) for n in numbers}), 1000)

    def test_fresh_keys_differ(self) -> None:
        keys = {KeyMaterial.generate(i).key for i in range(200)}
        ivs = {KeyMaterial.generate(i).iv for i in range(200)}
        self.assertEqual((len(keys), len(ivs)), (200, 200))

    def test_sender_refuses_to_exceed_the_packet_limit(self) -> None:
        sender = SendKey(KeyMaterial.generate(1), limit=3)
        for _ in range(3):
            sender.seal(PT_REGISTER, b"")
        self.assertTrue(sender.exhausted)
        with self.assertRaises(PacketError) as ctx:
            sender.seal(PT_REGISTER, b"")
        self.assertEqual(ctx.exception.reason, "key_exhausted")

    def test_receiver_rejects_numbers_at_or_above_the_limit(self) -> None:
        material = KeyMaterial.generate(1)
        sender = SendKey(material)
        sender.next_packet_number = 10
        data = sender.seal(PT_REGISTER, b"")
        with self.assertRaises(PacketError) as ctx:
            ReceiveKey(material, limit=10).open(data, 10)
        self.assertEqual(ctx.exception.reason, "key_exhausted")

    def test_replay_window(self) -> None:
        material = KeyMaterial.generate(9)
        sender, receiver = SendKey(material), ReceiveKey(material)
        sealed = [sender.seal(PT_REGISTER, b"") for _ in range(300)]
        order = [5, 3, 4, 5, 3, 299, 172, 171, 299]  # 171 is exactly 128 behind 299
        results = []
        for n in order:
            try:
                receiver.open(sealed[n], n)
                results.append("ok")
            except PacketError as exc:
                results.append(exc.reason)
        self.assertEqual(results, ["ok", "ok", "ok", "replay", "replay", "ok", "ok", "replay", "replay"])

    def test_failed_authentication_does_not_advance_the_window(self) -> None:
        material = KeyMaterial.generate(9)
        sender, receiver = SendKey(material), ReceiveKey(material)
        genuine = sender.seal(PT_REGISTER, b"")
        forged = genuine[:-1] + bytes([genuine[-1] ^ 0x80])
        with self.assertRaises(PacketError):
            receiver.open(forged, 0)
        self.assertEqual(receiver.open(genuine, 0), b"")  # the genuine packet is still accepted

    def test_window_bitmap(self) -> None:
        window = PacketWindow(4)
        for n in (0, 1, 2, 3):
            self.assertTrue(window.fresh(n))
            window.mark(n)
        self.assertFalse(window.fresh(0))
        window.mark(10)
        self.assertFalse(window.fresh(6))  # 4 behind the highest: outside a 4-packet window
        self.assertTrue(window.fresh(7))

    def test_key_material_parsing_and_repr(self) -> None:
        material = KeyMaterial.generate(77)
        self.assertEqual(KeyMaterial.parse(material.export()), material)
        self.assertNotIn(material.key.hex(), repr(material))
        for bad in ({**material.export(), "key_id": 0}, {**material.export(), "key_id": True},
                    {**material.export(), "key": "AAAA"}, {**material.export(), "iv": "!!"}, "x"):
            with self.subTest(str(bad)[:40]), self.assertRaises(ValueError):
                KeyMaterial.parse(bad)


class TcpFramingTests(unittest.TestCase):
    def test_vectors_decode(self) -> None:
        for vector in VECTORS["tcp_frames"]:
            with self.subTest(vector["name"]):
                decoder = FrameDecoder(MAX_CLIENT_FRAME)
                bodies = decoder.feed(bytes.fromhex(vector["hex"]))
                self.assertEqual(len(bodies), 1)
                self.assertEqual(parse_body(bodies[0]), vector["object"])

    def test_encoder_matches_vectors_semantically(self) -> None:
        for vector in VECTORS["tcp_frames"]:
            frame = encode_frame(vector["object"])
            self.assertEqual(json.loads(frame[4:].decode("utf-8")), vector["object"])
            self.assertEqual(int.from_bytes(frame[:4], "big"), len(frame) - 4)

    def test_partial_reads_byte_by_byte(self) -> None:
        stream = encode_frame({"type": "ping", "t": 1}) + encode_frame({"type": "leave"})
        decoder = FrameDecoder(MAX_CLIENT_FRAME)
        bodies = []
        for i in range(len(stream)):
            bodies.extend(decoder.feed(stream[i:i + 1]))
        self.assertEqual([parse_body(b)["type"] for b in bodies], ["ping", "leave"])

    def test_multiple_frames_in_one_read(self) -> None:
        stream = b"".join(encode_frame({"type": "ping", "t": i}) for i in range(5))
        bodies = FrameDecoder(MAX_CLIENT_FRAME).feed(stream)
        self.assertEqual([parse_body(b)["t"] for b in bodies], [0, 1, 2, 3, 4])

    def test_zero_and_oversized_lengths_are_fatal(self) -> None:
        with self.assertRaises(FrameError):
            FrameDecoder(MAX_CLIENT_FRAME).feed(b"\x00\x00\x00\x00")
        with self.assertRaises(FrameError):
            FrameDecoder(MAX_CLIENT_FRAME).feed((MAX_CLIENT_FRAME + 1).to_bytes(4, "big"))


class MessageValidationTests(unittest.TestCase):
    def test_invalid_bodies(self) -> None:
        for raw in (b"\xff\xfe", b"not json", b"[1,2]", b'{"t":1}', b'{"type":5}'):
            with self.subTest(raw):
                with self.assertRaises(MessageError):
                    parse_body(raw)

    def test_field_types(self) -> None:
        validate_client_message({"type": "join", "session_id": 1})
        for mtype in ("call_accept", "call_decline", "call_cancel"):
            validate_client_message({"type": mtype, "invite_id": 7})
            for wrong in ({"type": mtype}, {"type": mtype, "invite_id": "7"}, {"type": mtype, "invite_id": -1}):
                with self.subTest(wrong), self.assertRaises(MessageError):
                    validate_client_message(wrong)
        bad = [
            {"type": "join"},
            {"type": "join", "session_id": "1"},
            {"type": "join", "session_id": True},
            {"type": "join", "session_id": -1},
            {"type": "join", "session_id": 2 ** 32},
            {"type": "talk_release", "session_id": 1},
            {"type": "hello", "protocol": 2, "username": 5},
            {"type": "voice_keys_ack"},
            {"type": "voice_keys_ack", "epoch": -1},
            {"type": "unknown"},
        ]
        for message in bad:
            with self.subTest(message):
                with self.assertRaises(MessageError):
                    validate_client_message(message)

    def test_usernames(self) -> None:
        self.assertEqual(normalize_username("  Ana María "), "Ana María")
        self.assertEqual(normalize_username("ojt_trainee-1.a"), "ojt_trainee-1.a")
        for bad in ("", "   ", "a" * 25, "bad/name", "emoji\U0001F600", "tab\tname"):
            with self.subTest(bad):
                self.assertIsNone(normalize_username(bad))
        self.assertEqual(normalize_username("a" * 24), "a" * 24)


if __name__ == "__main__":
    unittest.main()

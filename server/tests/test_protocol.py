import json
import unittest

import support  # noqa: F401  (adds the server directory to sys.path)
from netvoice.protocol import (
    MAX_CLIENT_FRAME,
    FrameDecoder,
    FrameError,
    MessageError,
    PacketError,
    decode_packet,
    encode_frame,
    encode_packet,
    normalize_username,
    parse_body,
    validate_client_message,
)

VECTORS = support.VECTORS


class UdpVectorTests(unittest.TestCase):
    def test_valid_vectors_decode_and_encode_exactly(self) -> None:
        for vector in VECTORS["udp_valid"]:
            with self.subTest(vector["name"]):
                data = bytes.fromhex(vector["hex"])
                packet = decode_packet(data)
                self.assertEqual(packet.type, vector["type"])
                self.assertEqual(packet.client_id, vector["client_id"])
                self.assertEqual(packet.session_id, vector["session_id"])
                self.assertEqual(packet.burst_id, vector["burst_id"])
                self.assertEqual(packet.sequence, vector["sequence"])
                self.assertEqual(packet.payload.hex(), vector["payload_hex"])
                rebuilt = encode_packet(packet.type, packet.client_id, packet.session_id,
                                        packet.burst_id, packet.sequence, packet.payload)
                self.assertEqual(rebuilt, data)

    def test_invalid_vectors_are_rejected_with_reason(self) -> None:
        for vector in VECTORS["udp_invalid"]:
            with self.subTest(vector["name"]):
                with self.assertRaises(PacketError) as ctx:
                    decode_packet(bytes.fromhex(vector["hex"]))
                self.assertEqual(ctx.exception.reason, vector["reason"])

    def test_oversized_datagram_rejected(self) -> None:
        data = encode_packet(3, 1, 1, 1, 0, bytes(640)) + b"\x00"
        with self.assertRaises(PacketError):
            decode_packet(data)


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
            {"type": "hello", "protocol": 1, "username": 5},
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

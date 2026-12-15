import asyncio
import contextlib
import datetime as dt
import inspect
import io
import ssl
import unittest
from ipaddress import IPv4Address
from types import SimpleNamespace
from unittest.mock import patch

import support

from netvoice import protocol
from netvoice.adapters import AdapterAddress, _windows_snapshot
from netvoice.hub import HubConfig
from netvoice.security import CertificateProblem, check_key_permissions
from netvoice.server import NetVoiceServer, ServerConfig
from netvoice.simclient import SimClient
from server.main import build_config, connection_addresses, load_tls, main, parse_args, watch_addresses

PKI = support.PKI


def tls_args(pair=None) -> list[str]:
    cert, key = pair or PKI.server
    return ["--tls-cert", str(cert), "--tls-key", str(key)]


def args(*extra: str, pair=None):
    return parse_args(tls_args(pair) + list(extra))


class MainTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config = build_config(args())
        self.assertEqual((config.host, config.tcp_port, config.udp_port), ("0.0.0.0", 6000, 6001))
        self.assertEqual(config.hub.udp_port, 6001)
        self.assertEqual(config.hub.groups, ("General", "Staff", "Trainees"))
        self.assertEqual(config.hub.floor_scope, "session")
        self.assertEqual(config.hub.max_talk_ms, 60000)

    def test_options(self) -> None:
        config = build_config(args("--groups", " A , B ", "--floor", "global", "--max-talk-seconds", "30"))
        self.assertEqual(config.hub.groups, ("A", "B"))
        self.assertEqual(config.hub.floor_scope, "global")
        self.assertEqual(config.hub.max_talk_ms, 30000)

    def test_port_options(self) -> None:
        config = build_config(args("--tcp-port", "5000", "--udp-port", "5001"))
        self.assertEqual((config.tcp_port, config.udp_port, config.hub.udp_port), (5000, 5001, 5001))

    def test_every_default_uses_the_protocol_ports(self) -> None:
        self.assertEqual((protocol.TCP_PORT, protocol.UDP_PORT), (6000, 6001))
        self.assertEqual((ServerConfig().tcp_port, ServerConfig().udp_port), (6000, 6001))
        self.assertEqual(HubConfig().udp_port, 6001)
        self.assertEqual(inspect.signature(SimClient).parameters["tcp_port"].default, 6000)

    def test_invalid_options_rejected(self) -> None:
        for argv in (["--groups", " , "], ["--groups", "A,a"], ["--max-talk-seconds", "1"], ["--floor", "x"]):
            with self.subTest(argv):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    parse_args(tls_args() + argv)

    # ENC-03 / ENC-04: the server cannot run without a usable certificate -----------------------
    def test_certificate_and_key_are_required(self) -> None:
        for argv in ([], ["--tls-cert", str(PKI.server[0])], ["--tls-key", str(PKI.server[1])]):
            with self.subTest(argv):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    parse_args(argv)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(tls_args() + ["--plaintext"])  # there is no such mode
        with self.assertRaisesRegex(ValueError, "TLS"):
            NetVoiceServer(ServerConfig())

    def test_valid_certificate_builds_a_tls_context(self) -> None:
        for host in ("0.0.0.0", "127.0.0.1"):
            with self.subTest(host):
                context, info, messages = load_tls(args("--host", host))
                self.assertIsInstance(context, ssl.SSLContext)
                self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
                self.assertEqual(info.ip_addresses, ("127.0.0.1",))
                self.assertIn("127.0.0.1", messages[0])
                self.assertIn(info.sha256, messages[0])
                self.assertFalse(any("WARNING" in line for line in messages))
                self.assertIs(build_config(args("--host", host), context).tls, context)

    def test_expiry_warning_within_thirty_days(self) -> None:
        _, info, _ = load_tls(args())
        _, _, messages = load_tls(args(), now=info.not_after - dt.timedelta(days=10))
        self.assertTrue(any(line.startswith("WARNING: the TLS certificate expires") for line in messages))

    def test_unusable_certificates_refused(self) -> None:
        mismatched = (PKI.server[0], PKI.wrong_ip[1])
        cases = {
            "expired": (PKI.expired, "127.0.0.1", "expired"),
            "not yet valid": (PKI.not_yet_valid, "127.0.0.1", "not valid before"),
            "client auth only": (PKI.client_auth_only, "127.0.0.1", "serverAuth"),
            "other address": (PKI.wrong_ip, "127.0.0.1", "does not name the bound address"),
            "key mismatch": (mismatched, "127.0.0.1", "cannot load"),
            "not a certificate": ((PKI.server[1], PKI.server[1]), "127.0.0.1", "not a PEM certificate"),
        }
        for name, (pair, host, reason) in cases.items():
            with self.subTest(name):
                with self.assertRaisesRegex(CertificateProblem, reason):
                    load_tls(args("--host", host, pair=pair))

    def test_main_refuses_to_start_with_an_unusable_certificate(self) -> None:
        for pair in (PKI.expired, (PKI.server[0], PKI.server[0].with_name("missing.key"))):
            with self.subTest(str(pair[0].name)):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr), patch("server.main.asyncio.run") as run:
                    self.assertEqual(main(tls_args(pair)), 1)
                run.assert_not_called()
                self.assertIn("cannot use its TLS certificate", stderr.getvalue())

    def test_private_key_permissions_checked_on_posix(self) -> None:
        with patch("netvoice.security.sys.platform", "linux"):
            for mode, allowed in ((0o100600, True), (0o100400, True), (0o100640, False), (0o100604, False)):
                with self.subTest(oct(mode)), patch("netvoice.security.os.stat",
                                                    return_value=SimpleNamespace(st_mode=mode)):
                    if allowed:
                        check_key_permissions("server.key")
                    else:
                        with self.assertRaisesRegex(CertificateProblem, "chmod 600"):
                            check_key_permissions("server.key")

    def test_windows_address_labels_use_type_and_hardware_flag(self) -> None:
        interfaces = [
            SimpleNamespace(luid=i, alias=name, if_type=kind, flags=flags, oper_status=status)
            for i, (name, kind, flags, status) in enumerate([
                ("Wireless", 71, 1, 1), ("Wired", 6, 1, 1), ("Ethernet", 6, 0, 1),
                ("Offline", 6, 1, 2), ("Loopback", 24, 0, 1), ("Wi-Fi Direct", 71, 0, 1),
            ])
        ]
        addresses = [
            SimpleNamespace(luid=i, dad_state=state, skip_as_source=skip,
                            sockaddr=bytes(4) + IPv4Address(ip).packed)
            for i, ip, state, skip in [
                (0, "192.0.2.1", 4, False), (0, "192.0.2.2", 1, False), (0, "192.0.2.3", 4, True),
                (1, "198.51.100.1", 4, False), (1, "169.254.1.2", 4, False),
                (2, "203.0.113.1", 4, False), (3, "192.0.2.4", 4, False),
                (4, "127.0.0.1", 4, False), (5, "203.0.113.2", 4, False),
            ]
        ]
        snapshot = _windows_snapshot(interfaces, addresses)
        self.assertEqual({(a.name, a.kind, str(a.address)) for a in snapshot}, {
            ("Wireless", "Wi-Fi", "192.0.2.1"), ("Wired", "Ethernet", "198.51.100.1"),
            ("Wired", "Ethernet", "169.254.1.2"), ("Ethernet", "Virtual/software", "203.0.113.1"),
            ("Wi-Fi Direct", "Virtual/software", "203.0.113.2"),
        })
        self.assertEqual({str(a.address) for a in snapshot if a.phone_candidate}, {"192.0.2.1", "198.51.100.1"})
        lines = "\n".join(connection_addresses(snapshot, "198.51.100.1"))
        self.assertIn("Ethernet (Wired): 198.51.100.1", lines)
        self.assertNotIn("192.0.2.1", lines)

    def test_addresses_missing_from_the_certificate_are_marked(self) -> None:
        wifi = AdapterAddress("Wi-Fi", "Wireless", IPv4Address("192.0.2.1"))
        wired = AdapterAddress("Ethernet", "Wired", IPv4Address("198.51.100.1"))
        virtual = AdapterAddress("Virtual/software", "vEthernet", IPv4Address("203.0.113.1"))
        lines = "\n".join(connection_addresses({wifi, wired, virtual}, "0.0.0.0", ("192.0.2.1",)))
        self.assertIn("Wi-Fi (Wireless): 192.0.2.1\n", lines)
        self.assertIn("Ethernet (Wired): 198.51.100.1 (not in the TLS certificate)", lines)
        self.assertIn("vEthernet): 203.0.113.1 (not in the TLS certificate)", lines)
        self.assertIn("Phones refuse an address that is not in the TLS certificate", lines)
        # Every phone address certified: no warning. Without certificate information: the earlier output.
        covered = "\n".join(connection_addresses({wifi, wired}, "0.0.0.0", ("192.0.2.1", "198.51.100.1")))
        self.assertNotIn("not in the TLS certificate", covered)
        self.assertNotIn("Phones refuse", covered)
        self.assertNotIn("not in the TLS certificate", "\n".join(connection_addresses({wifi, wired}, "0.0.0.0")))


class WatchAddressTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_monitor_updates_only_when_addresses_change(self) -> None:
        old = AdapterAddress("Wi-Fi", "Wireless", IPv4Address("192.0.2.1"))
        new = AdapterAddress("Wi-Fi", "Wireless", IPv4Address("192.0.2.2"))
        snapshots = [{old}, {old}, set(), {new}, {new}, asyncio.CancelledError()]
        with (
            patch("server.main.local_ipv4_addresses", side_effect=snapshots),
            patch("server.main.ADDRESS_POLL_SECONDS", 0),
            contextlib.redirect_stdout(io.StringIO()) as output,
            self.assertRaises(asyncio.CancelledError),
        ):
            await watch_addresses("0.0.0.0")
        lines = output.getvalue()
        self.assertEqual(lines.count("Server IPv4 addresses:"), 3)
        self.assertLess(lines.index("192.0.2.1"), lines.index("No active Wi-Fi or Ethernet IPv4"))
        self.assertLess(lines.index("No active Wi-Fi or Ethernet IPv4"), lines.index("192.0.2.2"))


if __name__ == "__main__":
    unittest.main()

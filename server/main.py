"""NetVoice server command-line entry point.

Usage (from the repository root, in the virtual environment with server/requirements.txt):

    python server\\main.py --tls-cert server.pem --tls-key server.key
                          [--host 0.0.0.0] [--tcp-port 6000] [--udp-port 6001]
                          [--groups "General,Staff,Trainees"] [--floor session|global]
                          [--max-talk-seconds 60] [--max-clients 64] [--verbose]

NetVoice 1.5.0 always encrypts: control over TLS, voice with AES-256-GCM. There is no plaintext mode.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import ipaddress
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from netvoice import __version__  # noqa: E402
from netvoice.adapters import AdapterAddress, local_ipv4_addresses  # noqa: E402
from netvoice.hub import HubConfig  # noqa: E402
from netvoice.protocol import TCP_PORT, UDP_PORT  # noqa: E402
from netvoice.server import NetVoiceServer, ServerConfig  # noqa: E402

log = logging.getLogger("netvoice.main")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="netvoice-server", description="NetVoice offline walkie-talkie relay server")
    parser.add_argument("--tls-cert", type=Path, required=True,
                        help="server certificate (PEM) issued by the NetVoice Communication CA")
    parser.add_argument("--tls-key", type=Path, required=True,
                        help="server private key (PEM, unencrypted, readable only by the server account)")
    parser.add_argument("--host", default="0.0.0.0", help="IPv4 address to bind (default: all interfaces)")
    parser.add_argument("--tcp-port", type=int, default=TCP_PORT, help=f"control port (default {TCP_PORT})")
    parser.add_argument("--udp-port", type=int, default=UDP_PORT, help=f"voice port (default {UDP_PORT})")
    parser.add_argument("--groups", default="General,Staff,Trainees", help="comma-separated group channel names")
    parser.add_argument("--floor", choices=("session", "global"), default="session",
                        help="speaking restriction: one speaker per session (default) or one for the whole server")
    parser.add_argument("--max-talk-seconds", type=int, default=60, help="maximum talk burst, 5-600 seconds")
    parser.add_argument("--max-clients", type=int, default=64)
    parser.add_argument("--stats-interval", type=float, default=30.0, help="seconds between statistics logs; 0 disables")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--version", action="version", version=f"netvoice-server {__version__}")
    args = parser.parse_args(argv)
    groups = tuple(g.strip() for g in args.groups.split(",") if g.strip())
    if not groups:
        parser.error("--groups must name at least one group")
    if len(set(g.casefold() for g in groups)) != len(groups):
        parser.error("--groups names must be unique")
    if not 5 <= args.max_talk_seconds <= 600:
        parser.error("--max-talk-seconds must be between 5 and 600")
    if not 1 <= args.max_clients <= 1000:
        parser.error("--max-clients must be between 1 and 1000")
    args.group_names = groups
    return args


def load_tls(args: argparse.Namespace, now: dt.datetime | None = None):
    """Check the certificate and key, then build the TLS context. Raises CertificateProblem or OSError."""
    from netvoice.security import (EXPIRY_WARNING, CertificateProblem, certificate_covers, check_key_permissions,
                                   inspect_certificate, server_context)

    now = now or dt.datetime.now(dt.timezone.utc)
    info = inspect_certificate(args.tls_cert, now)
    check_key_permissions(args.tls_key)
    context = server_context(args.tls_cert, args.tls_key)
    if not certificate_covers(info, args.host):
        raise CertificateProblem(f"the certificate does not name the bound address {args.host}")
    messages = [f"TLS certificate for {', '.join(info.ip_addresses)}; issuer {info.issuer}; "
                f"valid until {info.not_after:%Y-%m-%d} UTC; SHA-256 {info.sha256}"]
    if info.expires_within(EXPIRY_WARNING, now):
        messages.append(f"WARNING: the TLS certificate expires on {info.not_after:%Y-%m-%d %H:%M} UTC. "
                        "Issue a new certificate before then (DEPLOYMENT.md).")
    return context, info, messages


def build_config(args: argparse.Namespace, tls=None) -> ServerConfig:
    hub = HubConfig(
        groups=args.group_names,
        floor_scope=args.floor,
        max_talk_ms=args.max_talk_seconds * 1000,
        max_clients=args.max_clients,
        udp_port=args.udp_port,
    )
    return ServerConfig(host=args.host, tcp_port=args.tcp_port, udp_port=args.udp_port, hub=hub,
                        stats_interval_s=args.stats_interval, tls=tls)


ADDRESS_POLL_SECONDS = 2


def connection_addresses(addresses: set[AdapterAddress], bound_host: str,
                         certified: tuple[str, ...] | None = None) -> tuple[str, ...]:
    """Console lines listing the addresses phones may enter. With ``certified`` (the iPAddress names of the TLS
    certificate), addresses the certificate does not name are marked: phones refuse them (identity check)."""
    named = None if certified is None else {ipaddress.ip_address(ip) for ip in certified}
    preferred = []
    other = []
    uncovered = False
    for adapter in sorted(addresses):
        if bound_host != "0.0.0.0" and str(adapter.address) != bound_host:
            continue
        label = f"{adapter.kind} ({adapter.name})" if adapter.name else adapter.kind
        line = f"  {label}: {adapter.address}"
        if named is not None and adapter.address not in named:
            line += " (not in the TLS certificate)"
            uncovered = uncovered or adapter.phone_candidate
        if adapter.phone_candidate:
            preferred.append(line)
        else:
            reason = " (link-local)" if adapter.address.is_link_local else ""
            other.append(line + reason)
    lines = ["Server IPv4 addresses" + (":" if bound_host == "0.0.0.0" else f" (bound to {bound_host}):")]
    if preferred:
        lines.extend(preferred)
        lines.append("Enter the Wi-Fi or Ethernet address reachable from your phone.")
        if uncovered:
            lines.append("Phones refuse an address that is not in the TLS certificate (\"Server identity verification "
                         "failed\"). Use a certified address or issue a certificate for it (DEPLOYMENT.md).")
    else:
        lines.append("  No active Wi-Fi or Ethernet IPv4 address available for phones.")
    if other:
        lines.append("Other IPv4 addresses (check the adapter and network before using):")
        lines.extend(other)
    return tuple(lines)


async def watch_addresses(bound_host: str, certified: tuple[str, ...] | None = None) -> None:
    previous = None
    while True:
        try:
            addresses = await asyncio.to_thread(local_ipv4_addresses)
            lines = connection_addresses(addresses, bound_host, certified)
        except OSError as exc:
            lines = (f"Could not refresh server IPv4 addresses: {exc}. Check the connected adapter with ipconfig.",)
        if lines != previous:
            print("\n".join(lines), flush=True)
            previous = lines
        await asyncio.sleep(ADDRESS_POLL_SECONDS)


async def serve(config: ServerConfig, tls_messages: tuple[str, ...] = (),
                certified: tuple[str, ...] | None = None) -> None:
    server = NetVoiceServer(config)
    await server.start()
    groups = ", ".join(f"{i}={n}" for i, n in enumerate(config.hub.groups, start=1)) if config.hub else ""
    print(f"NetVoice server {__version__} ready: TCP {server.tcp_port} (TLS), UDP {server.udp_port} "
          f"(AES-256-GCM), floor={server.hub.config.floor_scope}, groups: {groups}", flush=True)
    for line in tls_messages:
        print(line, flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        await watch_addresses(server.bound_host, certified)
    finally:
        await server.close()
        logging.getLogger("netvoice.server").info("stopped; stats=%s", dict(sorted(server.hub.stats.items())))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    from netvoice.security import CertificateProblem

    try:
        tls, info, tls_messages = load_tls(args)
    except (CertificateProblem, OSError) as exc:
        print(f"NetVoice server cannot use its TLS certificate: {exc}", file=sys.stderr, flush=True)
        return 1
    try:
        asyncio.run(serve(build_config(args, tls), tuple(tls_messages), tuple(info.ip_addresses)))
    except KeyboardInterrupt:
        print("NetVoice server stopped.", flush=True)
    except OSError as exc:
        print(f"NetVoice server failed to start: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

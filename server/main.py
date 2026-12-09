"""NetVoice server command-line entry point.

Usage (from the repository root):

    python server\\main.py [--host 0.0.0.0] [--tcp-port 6000] [--udp-port 6001]
                          [--groups "General,Staff,Trainees"] [--floor session|global]
                          [--max-talk-seconds 60] [--max-clients 64] [--verbose]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from netvoice import __version__  # noqa: E402
from netvoice.hub import HubConfig  # noqa: E402
from netvoice.protocol import TCP_PORT, UDP_PORT  # noqa: E402
from netvoice.server import NetVoiceServer, ServerConfig  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="netvoice-server", description="NetVoice offline walkie-talkie relay server")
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


def build_config(args: argparse.Namespace) -> ServerConfig:
    hub = HubConfig(
        groups=args.group_names,
        floor_scope=args.floor,
        max_talk_ms=args.max_talk_seconds * 1000,
        max_clients=args.max_clients,
        udp_port=args.udp_port,
    )
    return ServerConfig(host=args.host, tcp_port=args.tcp_port, udp_port=args.udp_port, hub=hub,
                        stats_interval_s=args.stats_interval)


def local_ipv4_addresses() -> list[str]:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return sorted({info[4][0] for info in infos if not info[4][0].startswith("127.")})


async def serve(config: ServerConfig) -> None:
    server = NetVoiceServer(config)
    await server.start()
    groups = ", ".join(f"{i}={n}" for i, n in enumerate(config.hub.groups, start=1)) if config.hub else ""
    print(f"NetVoice server {__version__} ready: TCP {server.tcp_port}, UDP {server.udp_port}, "
          f"floor={server.hub.config.floor_scope}, groups: {groups}", flush=True)
    addresses = local_ipv4_addresses()
    if addresses:
        print("Enter one of these laptop addresses in the app: " + ", ".join(addresses), flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await server.close()
        logging.getLogger("netvoice.server").info("stopped; stats=%s", dict(sorted(server.hub.stats.items())))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        asyncio.run(serve(build_config(args)))
    except KeyboardInterrupt:
        print("NetVoice server stopped.", flush=True)
    except OSError as exc:
        print(f"NetVoice server failed to start: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

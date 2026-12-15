#!/usr/bin/env python3
"""Upgrade ONE existing NetVoice server container on a Docker host to this NetVoice version (DEPLOYMENT.md §8).

Commands (run on the Docker host, from a checkout of this repository, as a user allowed to use Docker):

    request    build the image and create the server private key and certificate request in it (the key stays
               on this host); no container is changed
    preflight  read-only: recognise the NetVoice container, check the TLS files, print the plan
    build      build the NetVoice image and check its runtime and the TLS material inside it (no container changes)
    upgrade    build and check, back up, replace the NetVoice container, run the readiness check, and roll back
               automatically if the new server is not ready (needs --confirm <container>)
    readiness  check a running NetVoice 1.5 container from inside it (TLS identity, version, UDP registration)
    rollback   return to the container saved by an upgrade (needs --record and --confirm)

What it changes, and nothing else:
- builds an image ``netvoice-server:<version>-<timestamp>``;
- commits the old container to ``netvoice-server-backup:<timestamp>`` and saves its configuration as JSON;
- sets the old container's restart policy to "no", stops it and renames it ``<name>-backup-<timestamp>``;
  it is kept, not removed;
- creates the new container under the old name with exactly the old port mappings, network, restart policy and
  log settings, the certificate, key and CA mounted read-only, and no added capability.

It never removes a container or image, never changes a network, firewall or other container, and never uses sudo.
Every Docker command it runs is written to the backup folder's ``deploy.log``. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SERVER_DIR = REPO / "server"
DOCKERFILE = HERE / "Dockerfile"
DEFAULT_CA = REPO / "release" / "trust" / "netvoice-comm-ca.pem"
DEFAULT_BASE_IMAGE = "python:3.13-slim-trixie"
IMAGE_REPOSITORY = "netvoice-server"
BACKUP_REPOSITORY = "netvoice-server-backup"
TLS_DIR = "/etc/netvoice/tls"
CERT_IN, KEY_IN, CA_IN = f"{TLS_DIR}/server.pem", f"{TLS_DIR}/server.key", f"{TLS_DIR}/ca.pem"
NETVOICE_PORTS = ("6000/tcp", "6001/udp")
CARRIED_OPTIONS = ("--groups", "--floor", "--max-talk-seconds", "--max-clients", "--stats-interval")
DEPLOY_LABEL = "org.netvoice.deploy"


class DeployError(Exception):
    """A check failed or a step could not be completed; the message says what to do."""


def netvoice_version() -> str:
    text = (SERVER_DIR / "netvoice" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise DeployError("cannot read the NetVoice version from server/netvoice/__init__.py")
    return match.group(1)


def timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


# --------------------------------------------------------------------------------------------- Docker access
class Docker:
    """The only path to Docker. Read-only commands run freely; commands that change something run only against
    the containers in ``allowed``, which holds the one NetVoice container named by the operator and the containers
    this tool creates."""

    READ_ONLY = frozenset({"version", "inspect", "logs"})

    def __init__(self, log_file: Path | None = None,
                 runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> None:
        self.allowed: set[str] = set()
        self.log_file = log_file
        self.runner = runner

    def allow(self, *names: str) -> None:
        self.allowed.update(name for name in names if name)

    def _log(self, text: str) -> None:
        if self.log_file is not None:
            with self.log_file.open("a", encoding="utf-8") as log:
                log.write(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S}Z {text}\n")

    def _run(self, args: Sequence[str], timeout: float | None, check: bool) -> subprocess.CompletedProcess[str]:
        self._log("$ docker " + shlex.join(args))
        try:
            result = self.runner(["docker", *args], capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError as exc:
            raise DeployError("the docker command was not found on this host") from exc
        except subprocess.TimeoutExpired as exc:
            raise DeployError(f"docker {args[0]} did not finish within {timeout:.0f} s") from exc
        self._log(f"  exit {result.returncode}")
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()
            raise DeployError(f"docker {args[0]} failed: {detail[-1] if detail else 'no output'}")
        return result

    def read(self, *args: str, timeout: float | None = 60, check: bool = True) -> subprocess.CompletedProcess[str]:
        command = args[0]
        if command == "image" and args[1:2] == ("inspect",):
            pass
        elif command not in self.READ_ONLY:
            raise DeployError(f"refused: docker {command} is not a read-only command")
        return self._run(args, timeout, check)

    def change(self, args: Sequence[str], targets: Sequence[str], timeout: float | None = 120,
               check: bool = True) -> subprocess.CompletedProcess[str]:
        """Run a command that changes ``targets`` (container names or ids), each of which must be allowed."""
        command = args[0]
        if command not in {"commit", "create", "exec", "rename", "start", "stop", "update"}:
            raise DeployError(f"refused: docker {command} is not used by the NetVoice deployment")
        if not targets:
            raise DeployError(f"refused: docker {command} without a target")
        for target in targets:
            if target not in self.allowed:
                raise DeployError(f"refused: docker {command} on {target!r}, which is not the NetVoice container")
        if command == "update" and (len(args) != 4 or args[1] != "--restart"):
            raise DeployError("refused: only the restart policy of the NetVoice container may be updated")
        return self._run(args, timeout, check)

    def build(self, args: Sequence[str], timeout: float = 1800) -> subprocess.CompletedProcess[str]:
        if args[0] != "build":
            raise DeployError("refused: not a build")
        return self._run(args, timeout, True)

    def check_run(self, args: Sequence[str], timeout: float = 120) -> subprocess.CompletedProcess[str]:
        """A throwaway check container: removed on exit, no network, read-only file system."""
        if args[0] != "run" or "--rm" not in args or "--read-only" not in args:
            raise DeployError("refused: check containers must use --rm and --read-only")
        index = list(args).index("--network") if "--network" in args else -1
        if index < 0 or args[index + 1] != "none":
            raise DeployError("refused: check containers must use --network none")
        return self._run(args, timeout, False)

    def inspect(self, name: str) -> dict[str, Any] | None:
        result = self.read("inspect", "--type", "container", name, check=False)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data[0] if data else None


# ------------------------------------------------------------------------------ the existing container
@dataclass(frozen=True)
class Binding:
    host_ip: str  # "" for every address
    host_port: str
    container_port: str  # e.g. "6000/tcp"

    def publish(self) -> str:
        if not self.host_ip:
            return f"{self.host_port}:{self.container_port}"
        ip = ipaddress.ip_address(self.host_ip)
        host = f"[{ip}]" if ip.version == 6 else str(ip)
        return f"{host}:{self.host_port}:{self.container_port}"


def port_bindings(info: dict[str, Any]) -> list[Binding]:
    """The container's published ports. Docker lists 0.0.0.0 and :: separately for one ``-p``; both mean all."""
    result: set[Binding] = set()
    for container_port, entries in ((info.get("HostConfig") or {}).get("PortBindings") or {}).items():
        for entry in entries or []:
            host_ip = entry.get("HostIp") or ""
            if host_ip in ("0.0.0.0", "::"):
                host_ip = ""
            result.add(Binding(host_ip, entry.get("HostPort") or "", container_port))
    return sorted(result, key=lambda b: (b.container_port, b.host_ip, b.host_port))


def command_line(info: dict[str, Any]) -> list[str]:
    config = info.get("Config") or {}
    return list(config.get("Entrypoint") or []) + list(config.get("Cmd") or [])


def manager_problem(info: dict[str, Any]) -> str | None:
    """A container that Docker Compose or Swarm manages must be changed through that manager: replacing it here
    would be undone, possibly back to the old version, by the next ``docker compose up``."""
    labels = (info.get("Config") or {}).get("Labels") or {}
    if "com.docker.swarm.service.name" in labels:
        return f"it belongs to the Swarm service {labels['com.docker.swarm.service.name']!r}; update that service"
    project = labels.get("com.docker.compose.project")
    if project:
        files = labels.get("com.docker.compose.project.config_files", "its compose file")
        return (f"Docker Compose project {project!r} ({files}) manages it; change the NetVoice service there "
                "(DEPLOYMENT.md §8.6), or pass --allow-compose-managed and update that file in the same window")
    return None


def netvoice_problem(info: dict[str, Any], allow_port_remap: bool = False) -> str | None:
    """Why this container is not recognisably the NetVoice server, or None."""
    network = (info.get("HostConfig") or {}).get("NetworkMode") or "default"
    if network == "none" or network.startswith("container:"):
        return f"its network mode {network!r} cannot serve phones"
    if network == "host":
        if not any(arg.endswith("main.py") for arg in command_line(info)):
            return "it uses the host network and its command does not run main.py"
        return None
    bindings = port_bindings(info)
    published = {b.container_port for b in bindings}
    missing = [port for port in NETVOICE_PORTS if port not in published]
    if missing:
        return f"it does not publish {', '.join(missing)}, so it is not the NetVoice server"
    for binding in bindings:
        if binding.container_port in NETVOICE_PORTS:
            if not binding.host_port:
                return f"{binding.container_port} is published to a random host port"
            if binding.host_port != binding.container_port.split("/")[0] and not allow_port_remap:
                return (f"{binding.container_port} is published on host port {binding.host_port}; phones use "
                        "6000/6001 (rehearsals only: --allow-port-remap)")
    return None


def carried_arguments(info: dict[str, Any]) -> list[str]:
    """NetVoice options of the old command line that the new server keeps (groups, floor, limits)."""
    args = command_line(info)
    carried: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        name, _, inline = arg.partition("=")
        if name in CARRIED_OPTIONS:
            if inline:
                carried += [name, inline]
            elif index + 1 < len(args):
                carried += [name, args[index + 1]]
                index += 1
        index += 1
    return carried


def old_main_path(info: dict[str, Any]) -> str | None:
    return next((arg for arg in command_line(info) if arg.endswith("main.py")), None)


def restart_policy(info: dict[str, Any]) -> str:
    policy = (info.get("HostConfig") or {}).get("RestartPolicy") or {}
    name = policy.get("Name") or "no"
    count = policy.get("MaximumRetryCount") or 0
    return f"{name}:{count}" if name == "on-failure" and count else name


def network_arguments(info: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``docker create`` arguments for the old network and ports, and warnings about what is not carried."""
    host_config = info.get("HostConfig") or {}
    network = host_config.get("NetworkMode") or "default"
    warnings: list[str] = []
    if network == "host":
        return ["--network", "host"], warnings
    args: list[str] = []
    if network not in ("default", "bridge"):
        args += ["--network", network]
        endpoint = ((info.get("NetworkSettings") or {}).get("Networks") or {}).get(network) or {}
        if endpoint.get("IPAMConfig") or [a for a in endpoint.get("Aliases") or [] if a != info.get("Name", "")[1:]]:
            warnings.append(f"static addresses or aliases on network {network!r} are not carried over")
    for binding in port_bindings(info):
        args += ["-p", binding.publish()]
    return args, warnings


def log_arguments(info: dict[str, Any]) -> list[str]:
    config = (info.get("HostConfig") or {}).get("LogConfig") or {}
    if not config.get("Type"):
        return []
    args = ["--log-driver", config["Type"]]
    for key, value in sorted((config.get("Config") or {}).items()):
        args += ["--log-opt", f"{key}={value}"]
    return args


# ------------------------------------------------------------------------------------- TLS material
@dataclass(frozen=True)
class Tls:
    cert: Path
    key: Path
    ca: Path
    public_ips: tuple[str, ...]
    allow_test_ca: bool

    @property
    def owner(self) -> str:
        info = self.key.stat()
        return f"{info.st_uid}:{info.st_gid}"

    def mounts(self) -> list[str]:
        args: list[str] = []
        for source, target in ((self.cert, CERT_IN), (self.key, KEY_IN), (self.ca, CA_IN)):
            args += ["--mount", f"type=bind,src={source},dst={target},readonly"]
        return args


def check_tls_files(tls: Tls) -> list[str]:
    """Host-side checks before Docker is involved. Returns warnings; raises DeployError on a problem."""
    for label, path in (("certificate", tls.cert), ("private key", tls.key), ("CA certificate", tls.ca)):
        if not path.is_file():
            raise DeployError(f"{label} not found: {path}")
    if os.name == "posix":
        mode = tls.key.stat().st_mode & 0o777
        if mode & 0o077:
            raise DeployError(f"{tls.key} can be read by other users (mode {mode:o}); run: chmod 600 {tls.key}")
    warnings: list[str] = []
    if not tls.allow_test_ca:
        if not DEFAULT_CA.is_file():
            raise DeployError(f"{DEFAULT_CA} is missing: the owner creates the Communication CA first (DEPLOYMENT.md §3)")
        if tls.ca.read_bytes().strip() != DEFAULT_CA.read_bytes().strip():
            raise DeployError(f"{tls.ca} is not the Communication CA compiled into the app ({DEFAULT_CA})")
    if os.name == "posix" and tls.owner.startswith("0:"):
        warnings.append("the private key belongs to root, so the server container runs as root; "
                        "a dedicated owner (chown) lets it run unprivileged")
    return warnings


def check_arguments(tls: Tls, accept_openssl: str | None) -> list[str]:
    args = ["python3", "-m", "netvoice.deploycheck", "--tls-cert", CERT_IN, "--tls-key", KEY_IN, "--ca", CA_IN]
    for address in tls.public_ips:
        args += ["--public-ip", address]
    if tls.allow_test_ca:
        args.append("--allow-test-ca")
    if accept_openssl:
        args += ["--accept-distribution-openssl", accept_openssl]
    return args


# ------------------------------------------------------------------------------------- image
def build_context(destination: Path, wheels: Path | None) -> None:
    shutil.copytree(SERVER_DIR, destination / "server",
                    ignore=shutil.ignore_patterns("tests", "deploy", "__pycache__", "*.pyc", ".netvoice-dev"))
    (destination / "wheels").mkdir()
    if wheels is not None:
        found = sorted(wheels.glob("*.whl"))
        if not found:
            raise DeployError(f"no .whl files in {wheels}")
        for wheel in found:
            shutil.copy2(wheel, destination / "wheels" / wheel.name)
    else:
        (destination / "wheels" / "README").write_text("no wheels: pip downloads from PyPI\n", encoding="utf-8")
    shutil.copy2(DOCKERFILE, destination / "Dockerfile")


def build_image(docker: Docker, tag: str, version: str, base_image: str, wheels: Path | None) -> None:
    with tempfile.TemporaryDirectory(prefix="netvoice-build-") as directory:
        context = Path(directory)
        build_context(context, wheels)
        args = ["build", "--tag", tag, "--build-arg", f"BASE_IMAGE={base_image}",
                "--build-arg", f"NETVOICE_VERSION={version}", "--label", f"{DEPLOY_LABEL}.built={timestamp()}"]
        if wheels is not None:
            args += ["--network", "none"]  # offline: the dependency can only come from the supplied wheels
        print(f"building {tag} from {base_image}" + (" (offline, supplied wheels)" if wheels else ""), flush=True)
        docker.build([*args, str(context)])


def check_image(docker: Docker, image: str, tls: Tls, version: str, accept_openssl: str | None) -> None:
    """Run the runtime and TLS checks inside the image, in a throwaway container without network."""
    base = ["run", "--rm", "--network", "none", "--read-only", "--user", tls.owner if os.name == "posix" else "65534",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", *tls.mounts(), "--entrypoint"]
    result = docker.check_run([*base, "python3", image, "/opt/netvoice/server/main.py", "--version"])
    reported = result.stdout.strip()
    if result.returncode != 0 or reported != f"netvoice-server {version}":
        raise DeployError(f"the image reports {reported or result.stderr.strip()!r}, expected netvoice-server {version}")
    print(f"OK    image runs {reported}", flush=True)
    command = check_arguments(tls, accept_openssl)
    result = docker.check_run([*base, command[0], image, *command[1:]])
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        raise DeployError("the runtime or TLS check failed inside the image (see above); nothing was changed")


# ------------------------------------------------------------------------------------- readiness
def container_state(docker: Docker, name: str) -> dict[str, Any]:
    info = docker.inspect(name)
    return (info or {}).get("State") or {}


def logs(docker: Docker, name: str) -> str:
    result = docker.read("logs", name, check=False)
    return result.stdout + result.stderr


def readiness(docker: Docker, name: str, check_address: str, version: str, timeout: float = 30.0) -> None:
    """Wait for the server's ready line, then connect from inside the container through ``check_address``."""
    deadline = time.monotonic() + timeout
    while True:
        info = docker.inspect(name) or {}
        state = info.get("State") or {}
        text = logs(docker, name)
        if not state.get("Running") or state.get("Restarting") or info.get("RestartCount"):
            tail = "\n".join(text.strip().splitlines()[-5:])
            raise DeployError(f"{name} is not running steadily (exit code {state.get('ExitCode')}, "
                              f"restarts {info.get('RestartCount', 0)}):\n{tail}")
        if f"NetVoice server {version} ready" in text:
            break
        if time.monotonic() > deadline:
            raise DeployError(f"{name} did not report ready within {timeout:.0f} s")
        time.sleep(0.5)
    for line in text.splitlines():
        if "ready:" in line or "TLS certificate for" in line or "WARNING" in line:
            print(f"      {line.strip()}", flush=True)
    labels = ((docker.inspect(name) or {}).get("Config") or {}).get("Labels") or {}
    if labels.get("org.netvoice.component") != "server":
        raise DeployError(f"{name} was not created from a NetVoice server image; not checking it")
    docker.allow(name)
    result = docker.change(["exec", name, "python3", "/opt/netvoice/server/sim_client.py", "--server", check_address,
                            "--ca", CA_IN, "--name", "ReadinessCheck"], [name], timeout=45, check=False)
    output = result.stdout.strip()
    expected = (f"server identity verified for {check_address}", f"server: netvoice-server/{version}",
                "UDP voice endpoint registered")
    if result.returncode != 0 or not all(text_ in output for text_ in expected):
        raise DeployError(f"readiness check through {check_address} failed:\n{output or result.stderr.strip()}")
    for line in output.splitlines():
        print(f"      {line}", flush=True)
    print(f"OK    readiness check through {check_address}", flush=True)


# ------------------------------------------------------------------------------------- the record
@dataclass
class Record:
    path: Path
    data: dict[str, Any] = field(default_factory=dict)

    def save(self, **changes: Any) -> None:
        self.data.update(changes)
        self.path.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Record":
        return cls(path, json.loads(path.read_text(encoding="utf-8")))


def archive_mounts(info: dict[str, Any], destination: Path) -> list[str]:
    """Copy the old container's bind-mounted files into a tar archive (read-only access)."""
    saved: list[str] = []
    with tarfile.open(destination, "w:gz") as archive:
        for mount in info.get("Mounts") or []:
            if mount.get("Type") == "bind" and Path(mount.get("Source", "")).exists():
                archive.add(mount["Source"], arcname=mount["Source"].lstrip("/"))
                saved.append(mount["Source"])
    return saved


# ------------------------------------------------------------------------------------- plan
@dataclass
class Plan:
    container: str
    info: dict[str, Any]
    tls: Tls
    image: str
    version: str
    stamp: str
    extra: list[str]
    warnings: list[str]
    stop_timeout: int = 10

    @property
    def backup_name(self) -> str:
        return f"{self.container}-backup-{self.stamp}"

    @property
    def staged_name(self) -> str:
        return f"{self.container}-netvoice-{self.version}-{self.stamp}"

    def server_arguments(self) -> list[str]:
        return ["--tls-cert", CERT_IN, "--tls-key", KEY_IN, *carried_arguments(self.info), *self.extra]

    def create_arguments(self) -> list[str]:
        network, warnings = network_arguments(self.info)
        self.warnings += [w for w in warnings if w not in self.warnings]
        user = self.tls.owner if os.name == "posix" else "65534:65534"
        return ["create", "--name", self.staged_name,
                "--label", f"{DEPLOY_LABEL}={self.stamp}", "--label", "org.netvoice.component=server",
                "--restart", restart_policy(self.info), "--init", "--user", user, "--read-only", "--tmpfs", "/tmp",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                *network, *log_arguments(self.info), *self.tls.mounts(), self.image, *self.server_arguments()]


def make_plan(docker: Docker, args: argparse.Namespace, stamp: str) -> Plan:
    docker.read("version", "--format", "{{.Server.Version}}")  # fails clearly if the daemon is unreachable
    info = docker.inspect(args.container)
    if info is None:
        raise DeployError(f"no container named {args.container!r}")
    problem = netvoice_problem(info, args.allow_port_remap)
    if problem:
        raise DeployError(f"{args.container} is not recognised as the NetVoice server: {problem}. Nothing was changed")
    managed = manager_problem(info)
    if managed and not (args.allow_compose_managed and "Compose" in managed):
        raise DeployError(f"{args.container}: {managed}. Nothing was changed")
    tls = Tls(Path(args.tls_cert).resolve(), Path(args.tls_key).resolve(), Path(args.ca).resolve(),
              tuple(args.public_ip), args.allow_test_ca)
    warnings = check_tls_files(tls)
    if managed:
        warnings.append(f"{managed.split(';')[0]}: update the compose file in this window, or the next "
                        "'docker compose up' recreates the old server")
    version = netvoice_version()
    image = args.image or f"{IMAGE_REPOSITORY}:{version}-{stamp}"
    return Plan(args.container, info, tls, image, version, stamp, list(args.server_arg or []), warnings,
                getattr(args, "stop_timeout", 10))


def print_plan(plan: Plan) -> None:
    info = plan.info
    state = info.get("State") or {}
    create = plan.create_arguments()
    print(f"NetVoice container: {plan.container} (id {info['Id'][:12]}, image {info.get('Config', {}).get('Image')}, "
          f"{'running' if state.get('Running') else 'stopped'}, restart {restart_policy(info)})")
    print("Ports kept: " + (", ".join(b.publish() for b in port_bindings(info)) or "host network"))
    print("Options kept: " + (" ".join(carried_arguments(info)) or "none"))
    print(f"Certificate: {plan.tls.cert} for {', '.join(plan.tls.public_ips)}; key {plan.tls.key} "
          f"(container user {plan.tls.owner if os.name == 'posix' else '65534:65534'}); CA {plan.tls.ca}")
    print("Steps of 'upgrade':")
    print(f"  1. build {plan.image} and check its runtime and the TLS material inside it (no network)")
    print(f"  2. back up: configuration to record folder, docker commit {plan.container} {BACKUP_REPOSITORY}:{plan.stamp}")
    print(f"  3. docker {shlex.join(create)}")
    print(f"  4. docker update --restart no {plan.container}; docker stop -t {plan.stop_timeout} {plan.container}; "
          f"docker rename {plan.container} {plan.backup_name}")
    print(f"  5. docker rename {plan.staged_name} {plan.container}; docker start {plan.container}")
    print("  6. readiness check; on failure the old container is restored automatically")
    for warning in plan.warnings:
        print(f"WARN  {warning}")


# ------------------------------------------------------------------------------------- commands
def detect_old_version(docker: Docker, info: dict[str, Any]) -> str:
    main = old_main_path(info)
    if not main or not (info.get("State") or {}).get("Running"):
        return "unknown"
    result = docker.change(["exec", info["Id"], "python3", main, "--version"], [info["Id"]], timeout=30, check=False)
    match = re.search(r"netvoice-server\s+(\S+)", result.stdout + result.stderr)
    return match.group(1) if match else "unknown"


def switch(docker: Docker, record: Record, plan: Plan) -> None:
    old = plan.info["Id"]
    docker.change(["update", "--restart", "no", old], [old])
    if (plan.info.get("State") or {}).get("Running"):
        docker.change(["stop", "-t", str(plan.stop_timeout), old], [old], timeout=plan.stop_timeout + 60)
    docker.change(["rename", old, plan.backup_name], [old])
    record.save(status="old-stopped")
    docker.change(["rename", plan.staged_name, plan.container], [plan.staged_name])
    docker.change(["start", plan.container], [plan.container])
    record.save(status="switched")


def restore(docker: Docker, record: Record, park_as: str) -> None:
    """Put the saved container back under its name and in its previous state."""
    data = record.data
    name, old = data["container"], data["old_id"]
    new = data.get("new_id")
    docker.allow(old, *([new] if new else []))
    current = docker.inspect(name)
    if current is not None and current["Id"] != old:
        labels = (current.get("Config") or {}).get("Labels") or {}
        if current["Id"] != new or labels.get(DEPLOY_LABEL) != data["stamp"]:
            raise DeployError(f"{name} is not the container created by this upgrade; nothing was changed")
        docker.change(["update", "--restart", "no", new], [new])
        if (current.get("State") or {}).get("Running"):
            docker.change(["stop", "-t", "10", new], [new], timeout=70)
        docker.change(["rename", new, park_as], [new])
    elif current is None and new:
        staged = docker.inspect(new)
        if staged is not None:
            docker.change(["rename", new, park_as], [new])
    backup = docker.inspect(old)
    if backup is None:
        raise DeployError(f"the saved container {old[:12]} no longer exists; restore from {data['backup_image']}")
    if backup["Name"].lstrip("/") != name:
        docker.change(["rename", old, name], [old])
    docker.change(["update", "--restart", data["old_restart"], old], [old])
    if data["old_was_running"]:
        docker.change(["start", old], [old])
        time.sleep(2)
        if not container_state(docker, old).get("Running"):
            raise DeployError(f"the restored container {name} did not stay running; see: docker logs {name}")
    print(f"restored {name} (container {old[:12]}); the new container is kept as {park_as}", flush=True)


def command_preflight(args: argparse.Namespace) -> int:
    docker = Docker()
    plan = make_plan(docker, args, timestamp())
    print_plan(plan)
    print("PREFLIGHT PASSED: nothing was changed")
    return 0


def command_build(args: argparse.Namespace) -> int:
    docker = Docker()
    plan = make_plan(docker, args, timestamp())
    if not args.image:
        build_image(docker, plan.image, plan.version, args.base_image, args.wheels)
    check_image(docker, plan.image, plan.tls, plan.version, args.accept_distribution_openssl)
    print(f"BUILD PASSED: {plan.image} is ready; no container was changed. Use --image {plan.image} with upgrade.")
    return 0


def command_upgrade(args: argparse.Namespace) -> int:
    if args.confirm != args.container:
        raise DeployError("upgrade stops the NetVoice container: repeat its name with --confirm")
    stamp = timestamp()
    docker = Docker()
    plan = make_plan(docker, args, stamp)
    folder = Path(args.backup_dir).resolve() / f"{args.container}-{stamp}"
    folder.mkdir(parents=True)
    docker.log_file = folder / "deploy.log"
    print_plan(plan)
    if not args.image:
        build_image(docker, plan.image, plan.version, args.base_image, args.wheels)
    check_image(docker, plan.image, plan.tls, plan.version, args.accept_distribution_openssl)

    info = plan.info
    old_id = info["Id"]
    docker.allow(old_id, plan.container, plan.staged_name, plan.backup_name)
    (folder / "old-container.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    record = Record(folder / "record.json")
    record.save(stamp=stamp, container=plan.container, old_id=old_id, old_image=info.get("Image"),
                old_restart=restart_policy(info), old_was_running=bool((info.get("State") or {}).get("Running")),
                old_version=detect_old_version(docker, info), backup_name=plan.backup_name,
                staged_name=plan.staged_name, new_image=plan.image, new_version=plan.version, new_id=None,
                public_ips=list(plan.tls.public_ips), status="prepared")
    backup_image = f"{BACKUP_REPOSITORY}:{stamp}"
    docker.change(["commit", "--pause=false", old_id, backup_image], [old_id])
    record.save(backup_image=backup_image)
    if args.archive_mounts:
        saved = archive_mounts(info, folder / "old-mounts.tar.gz")
        record.save(archived_mounts=saved)
    print(f"OK    backup: {backup_image}, {folder}", flush=True)

    created = docker.change(plan.create_arguments(), [plan.staged_name])
    new_id = created.stdout.strip()
    docker.allow(new_id)
    record.save(new_id=new_id, status="created")
    print(f"OK    created {plan.staged_name}; stopping {plan.container} now (service interruption starts)", flush=True)
    started = time.monotonic()
    try:
        switch(docker, record, plan)
        readiness(docker, plan.container, args.check_address or plan.tls.public_ips[0], plan.version,
                  args.ready_timeout)
    except (DeployError, KeyboardInterrupt) as exc:
        print(f"FAIL  {exc}", flush=True)
        if args.no_rollback:
            record.save(status="failed")
            print(f"Automatic rollback disabled. Restore with: {sys.argv[0]} rollback --record {record.path} "
                  f"--confirm {plan.container}{' --before-publication' if needs_publication_ack(record) else ''}")
            return 1
        print("rolling back to the saved container ...", flush=True)
        restore(docker, record, f"{plan.container}-failed-{stamp}")
        record.save(status="rolled-back")
        print(f"ROLLED BACK after {time.monotonic() - started:.0f} s: {plan.container} runs the previous server again. "
              f"Record: {record.path}")
        return 1
    record.save(status="deployed")
    print(f"DEPLOYED {plan.container}: NetVoice server {plan.version} in {time.monotonic() - started:.0f} s of "
          f"interruption. Record: {record.path}")
    print("Next: the readiness check from another computer on the LAN and a 1.5.0 phone (DEPLOYMENT.md §8). "
          f"The previous container is kept as {plan.backup_name}.")
    return 0


def needs_publication_ack(record: Record) -> bool:
    old = record.data.get("old_version", "unknown")
    return old == "unknown" or version_tuple(old) < (1, 5)


def command_rollback(args: argparse.Namespace) -> int:
    record = Record.load(Path(args.record))
    if args.confirm != record.data["container"]:
        raise DeployError("rollback stops the running NetVoice container: repeat its name with --confirm")
    if needs_publication_ack(record) and not args.before_publication:
        raise DeployError(
            f"the saved server is version {record.data.get('old_version')} without encryption. NetVoice 1.5.0 apps "
            "never fall back to it, so this rollback is allowed only before 1.5.0 is published. If it has not been "
            "published, add --before-publication")
    docker = Docker(record.path.parent / "deploy.log")
    restore(docker, record, f"{record.data['container']}-rolledback-{timestamp()}")
    record.save(status="rolled-back")
    print(f"ROLLED BACK {record.data['container']} to the saved container ({record.data.get('old_version')}).")
    return 0


def command_request(args: argparse.Namespace) -> int:
    """Create the server key and CSR with the image's certificates.py, so the host needs no Python packages."""
    out = Path(args.out_dir).resolve()
    if (out / "server.key").exists() or (out / "server.csr").exists():
        raise DeployError(f"{out} already holds server.key or server.csr; move them away first")
    docker = Docker()
    docker.read("version", "--format", "{{.Server.Version}}")
    version = netvoice_version()
    image = args.image or f"{IMAGE_REPOSITORY}:{version}-{timestamp()}"
    if not args.image:
        build_image(docker, image, version, args.base_image, args.wheels)
    user = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "65534:65534"
    base = ["run", "--rm", "--network", "none", "--read-only", "--user", user, "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--entrypoint", "python3"]
    command = ["-m", "netvoice.deploycheck", "--runtime-only"]
    if args.accept_distribution_openssl:
        command += ["--accept-distribution-openssl", args.accept_distribution_openssl]
    result = docker.check_run([*base, image, *command])
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        raise DeployError("the image's runtime check failed (see above)")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    ips = [part for address in args.ip for part in ("--ip", address)]
    result = docker.check_run([*base, "--mount", f"type=bind,src={out},dst=/out", image,
                               "/opt/netvoice/server/certificates.py", "server-request", *ips,
                               "--key", "/out/server.key", "--csr", "/out/server.csr"])
    sys.stdout.write(result.stdout)
    if result.returncode != 0:
        raise DeployError(f"server-request failed: {(result.stderr or result.stdout).strip()}")
    print(f"REQUEST CREATED: send {out / 'server.csr'} (public) to the NetVoice owner; {out / 'server.key'} "
          f"stays on this host. Image {image} can be reused with --image.")
    return 0


def command_readiness(args: argparse.Namespace) -> int:
    docker = Docker()
    readiness(docker, args.container, args.check_address, netvoice_version(), args.ready_timeout)
    print("READY")
    return 0


def parse_ipv4(value: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an IPv4 address: {value}") from exc


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def target(p: argparse.ArgumentParser) -> None:
        p.add_argument("--container", required=True, help="name of the existing NetVoice container")
        p.add_argument("--tls-cert", required=True, help="server certificate (PEM) on this host")
        p.add_argument("--tls-key", required=True, help="server private key on this host (chmod 600)")
        p.add_argument("--ca", default=str(DEFAULT_CA), help=f"Communication CA certificate (default {DEFAULT_CA})")
        p.add_argument("--public-ip", type=parse_ipv4, action="append", required=True,
                       help="IPv4 address that phones type in; must be in the certificate (repeatable)")
        p.add_argument("--server-arg", action="append", metavar="ARG",
                       help="extra argument for the new server, e.g. --server-arg=--max-clients=80 (repeatable)")
        p.add_argument("--image", help="use an image already built by 'build' instead of building")
        p.add_argument("--base-image", default=DEFAULT_BASE_IMAGE, help=f"base image (default {DEFAULT_BASE_IMAGE})")
        p.add_argument("--wheels", type=Path, help="folder with the pinned wheels for an offline build")
        p.add_argument("--accept-distribution-openssl", metavar="REASON",
                       help="accept an OpenSSL line whose security fixes come from the OS vendor, with the reason")
        p.add_argument("--allow-test-ca", action="store_true", help="REHEARSALS ONLY: accept a development CA")
        p.add_argument("--allow-compose-managed", action="store_true",
                       help="replace a Compose-managed container anyway; its compose file must be updated too")
        p.add_argument("--allow-port-remap", action="store_true",
                       help="REHEARSALS ONLY: accept host ports other than 6000/6001")

    target(sub.add_parser("preflight", help="read-only checks and the plan"))
    target(sub.add_parser("build", help="build and check the image; no container changes"))
    upgrade = sub.add_parser("upgrade", help="replace the NetVoice container (maintenance window)")
    target(upgrade)
    upgrade.add_argument("--confirm", required=True, help="the container name again")
    upgrade.add_argument("--backup-dir", default="netvoice-deploy-backups", help="where records and backups go")
    upgrade.add_argument("--archive-mounts", action="store_true", help="also archive the old container's bind mounts")
    upgrade.add_argument("--check-address", type=parse_ipv4, help="address for the readiness check (default: first --public-ip)")
    upgrade.add_argument("--ready-timeout", type=float, default=30.0)
    upgrade.add_argument("--stop-timeout", type=int, default=10,
                         help="seconds the old server gets to stop before Docker ends it (default 10)")
    upgrade.add_argument("--no-rollback", action="store_true", help="leave a failed new container running for diagnosis")

    request = sub.add_parser("request", help="create the server key and certificate request on this host")
    request.add_argument("--ip", type=parse_ipv4, action="append", required=True, help="server IPv4 address (repeatable)")
    request.add_argument("--out-dir", required=True, help="folder for server.key and server.csr, e.g. /etc/netvoice/tls")
    request.add_argument("--image", help="use an image already built by this tool")
    request.add_argument("--base-image", default=DEFAULT_BASE_IMAGE)
    request.add_argument("--wheels", type=Path, help="folder with the pinned wheels for an offline build")
    request.add_argument("--accept-distribution-openssl", metavar="REASON")

    ready = sub.add_parser("readiness", help="check the running NetVoice container")
    ready.add_argument("--container", required=True)
    ready.add_argument("--check-address", type=parse_ipv4, required=True)
    ready.add_argument("--ready-timeout", type=float, default=30.0)

    back = sub.add_parser("rollback", help="restore the container saved by an upgrade")
    back.add_argument("--record", required=True, help="record.json written by upgrade")
    back.add_argument("--confirm", required=True, help="the container name again")
    back.add_argument("--before-publication", action="store_true",
                      help="confirm that NetVoice 1.5.0 has not been published (needed to return to an older server)")
    return parser.parse_args(argv)


COMMANDS = {"request": command_request, "preflight": command_preflight, "build": command_build, "upgrade": command_upgrade,
            "readiness": command_readiness, "rollback": command_rollback}


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except DeployError as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

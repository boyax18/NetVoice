"""Tests for the deployment tools: netvoice.deploycheck (in the runtime) and server/deploy/netvoice_deploy.py (on the
Docker host). Docker itself is not used here; the local Docker rehearsal is recorded in TEST_REPORT.md."""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

import support

from netvoice import deploycheck, pki

SPEC = importlib.util.spec_from_file_location("netvoice_deploy", support.REPO_DIR / "server" / "deploy" / "netvoice_deploy.py")
deploy = importlib.util.module_from_spec(SPEC)
sys.modules["netvoice_deploy"] = deploy
SPEC.loader.exec_module(deploy)

PKI = support.PKI
NOW = dt.datetime.now(dt.timezone.utc)


class OpenSslPolicyTests(unittest.TestCase):
    def test_supported_and_unsupported_lines(self) -> None:
        today = dt.date(2026, 12, 16)
        self.assertIsNone(deploycheck.openssl_problem((3, 5), today))
        self.assertIsNone(deploycheck.openssl_problem((4, 1), today))
        self.assertIn("2026-09-07", deploycheck.openssl_problem((3, 0), today))
        self.assertIn("end of upstream security support", deploycheck.openssl_problem((3, 6), today))
        self.assertIsNone(deploycheck.openssl_problem((3, 6), dt.date(2026, 10, 1)))
        self.assertIn("not a known", deploycheck.openssl_problem((2, 9), today))
        self.assertIn("2030-04-08", deploycheck.openssl_problem((3, 5), dt.date(2030, 5, 1)))

    def test_pinned_cryptography_version_is_read_from_the_requirements(self) -> None:
        import cryptography
        self.assertEqual(deploycheck.pinned_version("cryptography"), cryptography.__version__)
        self.assertIsNone(deploycheck.pinned_version("requests"))


class CertificateCheckTests(unittest.TestCase):
    def run_check(self, cert: Path, key: Path, ca: Path, ips: list[str], allow_test_ca: bool = True) -> deploycheck.Report:
        report = deploycheck.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            deploycheck.check_certificate(report, cert, key, ca, ips, allow_test_ca, NOW)
        return report

    def test_a_matching_certificate_passes(self) -> None:
        cert, key = PKI.issue("deploy-ok", ["192.168.3.32", "127.0.0.1"])
        self.assertEqual(self.run_check(cert, key, PKI.ca, ["192.168.3.32", "127.0.0.1"]).failures, [])

    def test_every_public_address_must_be_named(self) -> None:
        cert, key = PKI.server  # names 127.0.0.1 only
        failures = self.run_check(cert, key, PKI.ca, ["192.168.3.32"]).failures
        self.assertEqual(len(failures), 1)
        self.assertIn("does not name 192.168.3.32", failures[0])

    def test_a_certificate_from_another_ca_fails(self) -> None:
        cert, key = PKI.untrusted
        failures = self.run_check(cert, key, PKI.ca, ["127.0.0.1"]).failures
        self.assertTrue(any("not issued by" in f for f in failures), failures)

    def test_a_development_ca_needs_the_rehearsal_flag(self) -> None:
        ca_key = pki.new_key()
        ca_cert = pki.build_ca(ca_key, "NetVoice DEVELOPMENT CA (not for production)")
        ca = PKI._write("dev-ca.pem", pki.cert_pem(ca_cert))
        key = pki.new_key()
        cert = PKI._write("dev-server.pem", pki.cert_pem(
            pki.build_server_certificate(ca_key, ca_cert, key.public_key(), pki.parse_ips(["127.0.0.1"]))))
        key_file = PKI._write("dev-server.key", pki.key_pem(key))
        if sys.platform != "win32":
            key_file.chmod(0o600)
        self.assertTrue(any("development CA" in f for f in self.run_check(cert, key_file, ca, ["127.0.0.1"], False).failures))
        self.assertEqual(self.run_check(cert, key_file, ca, ["127.0.0.1"], True).failures, [])

    def test_expired_wrong_key_and_missing_files_fail(self) -> None:
        cert, key = PKI.expired
        self.assertTrue(any("expired" in f for f in self.run_check(cert, key, PKI.ca, ["127.0.0.1"]).failures))
        cert, _ = PKI.server
        _, other_key = PKI.wrong_ip
        self.assertTrue(any("private key" in f for f in self.run_check(cert, other_key, PKI.ca, ["127.0.0.1"]).failures))
        self.assertTrue(any("not found" in f for f in self.run_check(cert, PKI.dir / "missing.key", PKI.ca,
                                                                       ["127.0.0.1"]).failures))

    def test_the_command_line_reports_ready_or_not(self) -> None:
        cert, key = PKI.server
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = deploycheck.main(["--tls-cert", str(cert), "--tls-key", str(key), "--ca", str(PKI.ca),
                                       "--public-ip", "127.0.0.1", "--allow-test-ca",
                                       "--accept-distribution-openssl", "unit test"])
        self.assertEqual(status, 0, out.getvalue())
        self.assertIn("READY", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(deploycheck.main(["--tls-cert", str(cert), "--tls-key", str(key), "--ca", str(PKI.ca),
                                               "--public-ip", "10.9.8.7", "--allow-test-ca",
                                               "--accept-distribution-openssl", "unit test"]), 1)


def container(ports: dict[str, list[tuple[str, str]]] | None = None, network: str = "default",
              command: list[str] | None = None, restart: str = "unless-stopped", retries: int = 0) -> dict[str, Any]:
    ports = {"6000/tcp": [("0.0.0.0", "6000"), ("::", "6000")], "6001/udp": [("0.0.0.0", "6001"), ("::", "6001")]} \
        if ports is None else ports
    return {
        "Id": "a" * 64, "Name": "/netvoice", "Image": "sha256:" + "b" * 64,
        "State": {"Running": True},
        "Config": {"Image": "netvoice:1.3.0", "Entrypoint": None, "Labels": {},
                   "Cmd": command if command is not None else ["python3", "/app/server/main.py", "--groups",
                                                               "General,Faculty", "--floor=global", "--tcp-port", "6000"]},
        "HostConfig": {"NetworkMode": network, "RestartPolicy": {"Name": restart, "MaximumRetryCount": retries},
                       "PortBindings": {k: [{"HostIp": ip, "HostPort": port} for ip, port in v] for k, v in ports.items()},
                       "LogConfig": {"Type": "json-file", "Config": {"max-size": "10m"}}},
        "NetworkSettings": {"Networks": {}},
        "Mounts": [],
    }


class ContainerRecognitionTests(unittest.TestCase):
    def test_a_netvoice_container_is_recognised(self) -> None:
        self.assertIsNone(deploy.netvoice_problem(container()))
        self.assertIsNone(deploy.netvoice_problem(container(ports={}, network="host")))

    def test_other_containers_are_refused(self) -> None:
        self.assertIn("6001/udp", deploy.netvoice_problem(container(ports={"6000/tcp": [("", "6000")]})))
        self.assertIn("6000/tcp, 6001/udp", deploy.netvoice_problem(container(ports={"3306/tcp": [("", "3306")]})))
        self.assertIn("main.py", deploy.netvoice_problem(container(ports={}, network="host", command=["mysqld"])))
        self.assertIn("network mode", deploy.netvoice_problem(container(network="none")))
        self.assertIn("random host port", deploy.netvoice_problem(
            container(ports={"6000/tcp": [("", "")], "6001/udp": [("", "6001")]})))

    def test_compose_and_swarm_managed_containers_are_flagged(self) -> None:
        self.assertIsNone(deploy.manager_problem(container()))
        info = container()
        info["Config"]["Labels"] = {"com.docker.compose.project": "school",
                                    "com.docker.compose.project.config_files": "/srv/compose.yml"}
        self.assertIn("/srv/compose.yml", deploy.manager_problem(info))
        info["Config"]["Labels"] = {"com.docker.swarm.service.name": "netvoice"}
        self.assertIn("Swarm", deploy.manager_problem(info))

    def test_remapped_ports_need_the_rehearsal_flag(self) -> None:
        remapped = container(ports={"6000/tcp": [("127.0.0.1", "26000")], "6001/udp": [("127.0.0.1", "26001")]})
        self.assertIn("--allow-port-remap", deploy.netvoice_problem(remapped))
        self.assertIsNone(deploy.netvoice_problem(remapped, allow_port_remap=True))

    def test_ports_options_and_restart_policy_are_carried(self) -> None:
        info = container(ports={"6000/tcp": [("0.0.0.0", "6000"), ("::", "6000")],
                                "6001/udp": [("192.168.3.32", "6001")]}, restart="on-failure", retries=3)
        self.assertEqual([b.publish() for b in deploy.port_bindings(info)], ["6000:6000/tcp", "192.168.3.32:6001:6001/udp"])
        self.assertEqual(deploy.carried_arguments(info), ["--groups", "General,Faculty", "--floor", "global"])
        self.assertEqual(deploy.restart_policy(info), "on-failure:3")
        self.assertEqual(deploy.old_main_path(info), "/app/server/main.py")


class FakeRunner:
    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")


class DockerGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.runner = FakeRunner()
        self.docker = deploy.Docker(runner=self.runner)
        self.docker.allow("netvoice")

    def test_destructive_and_unrelated_commands_are_refused(self) -> None:
        for args in (["rm", "-f", "netvoice"], ["rmi", "x"], ["network", "rm", "x"], ["system", "prune", "-f"],
                     ["kill", "netvoice"], ["volume", "rm", "x"], ["compose", "down"]):
            with self.assertRaises(deploy.DeployError, msg=args):
                self.docker.change(args, ["netvoice"])
            with self.assertRaises(deploy.DeployError, msg=args):
                self.docker.read(*args)
        self.assertEqual(self.runner.commands, [])

    def test_changes_are_limited_to_the_netvoice_container(self) -> None:
        with self.assertRaises(deploy.DeployError):
            self.docker.change(["stop", "ssg_finance-db-1"], ["ssg_finance-db-1"])
        with self.assertRaises(deploy.DeployError):
            self.docker.change(["update", "--cpus", "2", "netvoice"], ["netvoice"])
        self.docker.change(["update", "--restart", "no", "netvoice"], ["netvoice"])
        self.docker.change(["stop", "-t", "20", "netvoice"], ["netvoice"])
        self.assertEqual(self.runner.commands, [["docker", "update", "--restart", "no", "netvoice"],
                                                ["docker", "stop", "-t", "20", "netvoice"]])

    def test_check_containers_have_no_network_and_are_removed(self) -> None:
        with self.assertRaises(deploy.DeployError):
            self.docker.check_run(["run", "--rm", "--read-only", "--network", "bridge", "image"])
        with self.assertRaises(deploy.DeployError):
            self.docker.check_run(["run", "--read-only", "--network", "none", "image"])
        self.docker.check_run(["run", "--rm", "--read-only", "--network", "none", "image"])


class ReadinessTests(unittest.TestCase):
    def test_a_restarting_server_fails_at_once(self) -> None:
        def runner(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            if command[1] == "inspect":
                info = {"Id": "c" * 64, "RestartCount": 2, "State": {"Running": True, "Restarting": False, "ExitCode": 2},
                        "Config": {"Labels": {"org.netvoice.component": "server"}}}
                return subprocess.CompletedProcess(command, 0, json.dumps([info]), "")
            return subprocess.CompletedProcess(command, 0, "", "main.py: error: --max-clients must be between 1 and 1000\n")
        with self.assertRaisesRegex(deploy.DeployError, "restarts 2"):
            deploy.readiness(deploy.Docker(runner=runner), "netvoice", "127.0.0.1", "1.5.0", timeout=30)


class PlanTests(unittest.TestCase):
    def test_the_new_container_keeps_exactly_the_old_ports_and_adds_none(self) -> None:
        cert, key = PKI.server
        tls = deploy.Tls(cert, key, PKI.ca, ("127.0.0.1",), True)
        plan = deploy.Plan("netvoice", container(), tls, "netvoice-server:1.5.0-x", "1.5.0", "x", ["--max-clients=80"], [])
        args = plan.create_arguments()
        published = [args[i + 1] for i, a in enumerate(args) if a == "-p"]
        self.assertEqual(published, ["6000:6000/tcp", "6001:6001/udp"])
        for expected in (["--restart", "unless-stopped"], ["--cap-drop", "ALL"], ["--log-driver", "json-file"],
                         ["--log-opt", "max-size=10m"], ["--name", "netvoice-netvoice-1.5.0-x"]):
            self.assertTrue(any(args[i:i + 2] == expected for i in range(len(args))), expected)
        self.assertIn("--read-only", args)
        self.assertEqual(args[args.index("netvoice-server:1.5.0-x") + 1:],
                         ["--tls-cert", deploy.CERT_IN, "--tls-key", deploy.KEY_IN, "--groups", "General,Faculty",
                          "--floor", "global", "--max-clients=80"])
        mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
        self.assertEqual(len(mounts), 3)
        self.assertTrue(all(m.endswith(",readonly") for m in mounts))

    def test_host_network_publishes_nothing(self) -> None:
        cert, key = PKI.server
        tls = deploy.Tls(cert, key, PKI.ca, ("127.0.0.1",), True)
        args = deploy.Plan("netvoice", container(ports={}, network="host"), tls, "img", "1.5.0", "x", [], []).create_arguments()
        self.assertNotIn("-p", args)
        self.assertTrue(any(args[i:i + 2] == ["--network", "host"] for i in range(len(args))))

    def test_production_requires_the_ca_compiled_into_the_app(self) -> None:
        cert, key = PKI.server
        with self.assertRaises(deploy.DeployError):
            deploy.check_tls_files(deploy.Tls(cert, key, PKI.ca, ("127.0.0.1",), False))
        with self.assertRaises(deploy.DeployError):
            deploy.check_tls_files(deploy.Tls(cert, PKI.dir / "missing.key", PKI.ca, ("127.0.0.1",), True))

    def test_rollback_to_an_unencrypted_server_needs_the_publication_acknowledgement(self) -> None:
        record = deploy.Record(Path("unused"), {"old_version": "1.3.0"})
        self.assertTrue(deploy.needs_publication_ack(record))
        record.data["old_version"] = "unknown"
        self.assertTrue(deploy.needs_publication_ack(record))
        record.data["old_version"] = "1.5.0"
        self.assertFalse(deploy.needs_publication_ack(record))


if __name__ == "__main__":
    unittest.main()

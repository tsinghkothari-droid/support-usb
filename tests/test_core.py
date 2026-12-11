import asyncio
import base64
import concurrent.futures
import json
from pathlib import Path
import subprocess
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from support_usb.api import create_app
from support_usb.guard import resolve_command
from support_usb.mcp_server import build_server
from support_usb.process import run_bounded
from support_usb.service import Service
from support_usb.state import Store
from support_usb import transport
from support_usb.__main__ import main

KEY = "ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + b"t" * 32).decode()


def pair_data(**overrides):
    data = dict(label="Test computer", host="127.0.0.1", port=22222, username="root",
                platform="linux", transport="session", mode="assisted", minutes=30,
                host_key=KEY, verified_fingerprint=transport.fingerprint(KEY))
    return data | overrides


def packet(**data):
    return "support-usb:" + base64.b64encode(json.dumps(data).encode()).decode()


class HermesConsoleTests(unittest.TestCase):
    def test_owner_can_open_close_and_revoke_a_tunnel(self):
        def run_tunnel(store, identifier, port, route, *, on_ready, stop, expected_device):
            self.assertEqual(route, "hermes-web")
            self.assertEqual(store.device(identifier), expected_device)
            on_ready()
            self.assertTrue(stop.wait(10))

        def confirm_gateway(tunnel):
            tunnel.started.set()

        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            store.identity.touch()
            target = store.pair(pair_data(transport="ssh"))
            read_only = store.pair(pair_data(transport="ssh", mode="diagnostics"))
            endpoint = f"/api/devices/{target['id']}/hermes"
            with (patch("support_usb.desktop.open_tunnel", side_effect=run_tunnel) as launch,
                  patch("support_usb.desktop.HermesTunnel.confirm_gateway", confirm_gateway),
                  TestClient(create_app(store), base_url="http://127.0.0.1") as client):
                self.assertEqual(client.post(endpoint).status_code, 403)
                client.headers["Authorization"] = "Bearer " + store.token
                self.assertEqual(client.post(f"/api/devices/{read_only['id']}/hermes").status_code, 403)
                opened = client.post(endpoint)
                self.assertEqual(opened.status_code, 200)
                url = opened.json()["url"]
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                self.assertEqual(client.post(endpoint).json()["url"], url)
                self.assertEqual(launch.call_count, 1)
                self.assertEqual(client.get("/api/overview").json()["hermes"], {target["id"]: url})
                self.assertEqual(client.post(endpoint + "/close").status_code, 200)
                self.assertEqual(client.get("/api/overview").json()["hermes"], {})
                self.assertEqual(client.post(endpoint).status_code, 200)
                self.assertEqual(client.post(f"/api/devices/{target['id']}/revoke").status_code, 200)
                self.assertEqual(client.get("/api/overview").json()["hermes"], {})
                self.assertEqual(client.post(endpoint).status_code, 403)
                fresh = store.pair(pair_data(transport="ssh"))
                self.assertEqual(client.post(f"/api/devices/{fresh['id']}/hermes").status_code, 200)
                shutdown = launch.call_args.kwargs["stop"]
                self.assertFalse(shutdown.is_set())
            self.assertTrue(shutdown.is_set())


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.device = self.store.pair(pair_data())

    def test_fingerprint_must_match(self):
        with self.assertRaises(ValueError):
            self.store.pair(pair_data(verified_fingerprint="SHA256:wrong"))

    def test_address_and_username_cannot_inject_options(self):
        for data in (pair_data(host="-oProxyCommand=bad"), pair_data(username="root;id"),
                     pair_data(host="fe80::1%invalid\nzone")):
            with self.assertRaises(ValueError):
                self.store.pair(data)

    def test_diagnostic_session_refuses_repair(self):
        target = self.store.pair(pair_data(mode="diagnostics"))
        with self.assertRaises(PermissionError):
            self.store.propose(target["id"], "touch /tmp/not-allowed")

    def test_expired_session_blocks_commands(self):
        with patch("support_usb.state.time.time", return_value=time.time() + 1801):
            with self.assertRaises(PermissionError):
                self.store.propose(self.device["id"], "id")

    def test_approval_exact_command_and_single_use(self):
        job = self.store.propose(self.device["id"], "printf 'approved'")
        with self.assertRaises(ValueError):
            self.store.claim(job["id"], "wrong")
        self.store.claim(job["id"], job["digest"])
        with self.assertRaises(PermissionError):
            self.store.claim(job["id"], job["digest"])

    def test_concurrent_approval_claims_only_once(self):
        job = self.store.propose(self.device["id"], "id")

        def claim(_):
            try:
                self.store.claim(job["id"], job["digest"])
                return True
            except PermissionError:
                return False

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(claim, range(4))), 1)

    def test_revoke_blocks_pending_and_future_operations(self):
        job = self.store.propose(self.device["id"], "id")
        self.store.revoke(self.device["id"])
        with self.assertRaises(PermissionError):
            self.store.claim(job["id"], job["digest"])
        self.assertEqual(self.store.job(job["id"])["status"], "revoked")

    def test_expired_approval_does_not_run(self):
        job = self.store.propose(self.device["id"], "id")
        with patch("support_usb.state.time.time", return_value=time.time() + 601):
            with self.assertRaises(PermissionError):
                self.store.claim(job["id"], job["digest"])

    def test_runner_failure_is_saved(self):
        job = self.store.propose(self.device["id"], "id")

        def failure(*args):
            raise OSError("connection lost")

        result = Service(self.store, runner=failure).approve(job["id"], job["digest"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("connection lost", result["result"]["stderr"])

    def test_installation_plan_does_not_call_transport(self):
        def forbidden(*args):
            self.fail("Installation plans must not execute commands")

        service = Service(self.store, runner=forbidden)
        for distro, guide, installer, step in (
            ("ubuntu", "UBUNTU-INSTALL.md", "ubuntu-24.04.4-desktop-amd64.iso", "Ubuntu Desktop 24.04"),
            ("fedora", "FEDORA-INSTALL.md", "Fedora-Everything-netinst-x86_64-44-1.7.iso", "Fedora 44 Everything"),
            ("debian", "DEBIAN-INSTALL.md", "distrib/netinst", "Debian 13 amd64 netinst"),
            ("mint", None, None, "explicitly select the installation disk"),
            ("mint", None, None, "explicitly select the installation disk"),
        ):
            with self.subTest(distro=distro):
                plan = service.installation_plan(self.device["id"], distro)
                self.assertFalse(plan["writes_disk"])
                self.assertEqual(plan["state"], "planning_only")
                self.assertIn(step, " ".join(plan["next_steps"]))
                if guide:
                    self.assertTrue(plan["guide_url"].endswith("/" + guide))
                    self.assertTrue(plan["installer_url"].endswith("/" + installer))
                else:
                    self.assertIsNone(plan["guide_url"])
                    self.assertEqual(plan["installer_url"], plan["distribution"]["url"])

    def test_ai_has_no_pair_or_approval_tool(self):
        server = build_server(self.temp.name)
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        self.assertEqual(names, {"list_devices", "diagnose", "propose_command", "command_status",
                                 "list_distributions", "plan_installation", "run_command"})

    def test_ai_execution_requires_explicit_delegated_session(self):
        def forbidden(*args):
            self.fail("AI execution must not reach the transport without delegated access")
        with self.assertRaises(PermissionError):
            Service(self.store, forbidden).run_command(self.device["id"], "id")

    def test_delegated_mode_executes_and_records_authorization(self):
        target = self.store.pair(pair_data(mode="delegated"))
        calls = []
        def runner(device, identity, packet):
            calls.append(packet)
            return dict(exit_code=0, stdout="ok", stderr="", timed_out=False, truncated=False)
        result = Service(self.store, runner).run_command(target["id"], "id")
        self.assertEqual(result["status"], "finished")
        self.assertEqual(len(calls), 1)
        self.assertIn("command_delegated", [row["event"] for row in self.store.audit()])
        self.store.revoke(target["id"])
        with self.assertRaises(PermissionError):
            Service(self.store, runner).run_command(target["id"], "id")
        self.assertEqual(len(calls), 1)

    def test_delegated_claim_cannot_upgrade_an_assisted_job(self):
        job = self.store.propose(self.device["id"], "id")
        with self.assertRaises(PermissionError):
            self.store.claim(job["id"], job["digest"], delegated=True)


class APITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.calls = []

        def runner(device, identity, request):
            self.calls.append((device, request))
            return dict(exit_code=0, stdout="test result", stderr="", timed_out=False, truncated=False)

        self.client = TestClient(create_app(self.store, runner), base_url="http://127.0.0.1:8731")
        self.addCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer " + self.store.token}

    def test_auth_required_and_wrong_token_refused(self):
        for headers in ({}, {"Authorization": "Bearer bad"}):
            self.assertEqual(self.client.get("/api/overview", headers=headers).status_code, 403)

    def test_cross_origin_and_rebinding_refused(self):
        for headers in ({"Origin": "https://attacker.invalid"}, {"Host": "attacker.invalid"}):
            self.assertEqual(self.client.get("/api/overview", headers=self.headers | headers).status_code, 403)

    def test_ui_csp_and_api_do_not_leak_token(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        self.assertNotIn(self.store.token, response.text)
        response = self.client.get("/api/overview", headers=self.headers)
        self.assertNotIn(self.store.token, response.text)

    def test_linux_connection_card_fills_fields_without_scanning_or_pairing(self):
        endpoint = "/api/connection-card"
        card = {
            "addresses": "fd00:0::2 192.0.2.8 127.0.0.1 :: fe80::2 192.0.2.8 invalid",
            "port": 22222, "username": "root", "transport": "session", "mode": "assisted",
            "fingerprint": transport.fingerprint(KEY), "expires": time.time() + 140,
        }
        with patch("support_usb.transport.scan") as scan:
            self.assertEqual(self.client.post(endpoint, json=card).status_code, 403)
            response = self.client.post(endpoint, json=card, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["addresses"], ["192.0.2.8", "fd00::2"])
            self.assertEqual(result["minutes"], 2)
            self.assertEqual(result["fingerprint"], card["fingerprint"])
            self.assertEqual(result["mode"], "assisted")
            for invalid in ({"username": "someone-else"}, {"mode": "delegated"}, {"port": 22}):
                self.assertEqual(self.client.post(endpoint, json=card | invalid, headers=self.headers).status_code, 422)
            for unusable in ({"expires": time.time() - 1}, {"addresses": ":: 127.0.0.1 fe80::1"}):
                self.assertEqual(self.client.post(endpoint, json=card | unusable, headers=self.headers).status_code, 400)
            scan.assert_not_called()
        self.assertEqual(self.store.devices(), [])

    def test_windows_connection_card_defaults_to_diagnostics(self):
        endpoint = "/api/connection-card"
        card = {"addresses": "192.0.2.8 fd00::2", "port": 22224, "username": "supportowner",
                "platform": "windows", "transport": "ssh", "fingerprint": transport.fingerprint(KEY)}
        result = self.client.post(endpoint, json=card, headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), card | {"addresses": ["192.0.2.8", "fd00::2"],
                                                "mode": "diagnostics", "minutes": 30})
        self.assertEqual(self.store.devices(), [])

    def test_full_approval_flow_and_replay(self):
        d = self.client.post("/api/devices", json=pair_data(), headers=self.headers).json()
        job = self.client.post(f"/api/devices/{d['id']}/commands", json={"command": "printf test"}, headers=self.headers).json()
        self.assertEqual(self.calls, [])
        url = f"/api/jobs/{job['id']}/approve"
        result = self.client.post(url, json={"digest": job["digest"]}, headers=self.headers)
        self.assertEqual(result.json()["result"]["stdout"], "test result")
        self.assertEqual(self.client.post(url, json={"digest": job["digest"]}, headers=self.headers).status_code, 403)
        self.assertEqual(len(self.calls), 1)

    def test_unknown_diagnostic_does_not_execute(self):
        d = self.store.pair(pair_data())
        response = self.client.post(f"/api/devices/{d['id']}/diagnose/injected-command", json={}, headers=self.headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.calls, [])

    def test_reconnect_uses_saved_ssh_identity_and_preserves_lease(self):
        device = self.store.pair(pair_data())
        url = f"/api/devices/{device['id']}/reconnect"
        self.assertEqual(self.client.post(url, json={"host": "192.0.2.42"}).status_code, 403)
        updated = self.client.post(url, json={"host": "192.0.2.42"}, headers=self.headers).json()
        attempted, request = self.calls[0]
        self.assertEqual(attempted["host"], "192.0.2.42")
        self.assertEqual(attempted["host_key"], device["host_key"])
        self.assertEqual(request["operation"], "diagnostic")
        self.assertEqual(request["name"], "system")
        self.assertEqual(updated, device | {"host": "192.0.2.42"})

    def test_reconnect_does_not_save_a_failed_or_revoked_address(self):
        device = self.store.pair(pair_data())
        service = Service(self.store, lambda *args: {"exit_code": 255, "timed_out": False})
        with self.assertRaises(ValueError):
            service.reconnect(device["id"], "192.0.2.42")
        self.assertEqual(self.store.device(device["id"]), device)

        def revoke_during_probe(*args):
            self.store.revoke(device["id"])
            return {"exit_code": 0, "timed_out": False}

        with self.assertRaises(PermissionError):
            Service(self.store, revoke_during_probe).reconnect(device["id"], "192.0.2.42")
        self.assertEqual(self.store.device(device["id"]), device | {"active": False})


    def test_failed_diagnostic_recovers_using_only_the_saved_local_name(self):
        device = self.store.pair(pair_data(local_hostname=" Test-PC.local. "))
        attempted_hosts = []

        def runner(candidate, identity, packet):
            attempted_hosts.append(candidate["host"])
            self.assertEqual(candidate["host_key"], device["host_key"])
            self.assertEqual(packet["name"], "system")
            return {"exit_code": 0 if candidate["host"] == "192.0.2.43" else 255, "timed_out": False}

        with patch("support_usb.transport.resolve_local", return_value=["192.0.2.42", "192.0.2.43"]) as lookup:
            result = Service(self.store, runner).diagnose(device["id"], "system")
        lookup.assert_called_once_with("test-pc.local")
        self.assertEqual(attempted_hosts, [device["host"], "192.0.2.42", "192.0.2.43"])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(self.store.device(device["id"]), device | {"host": "192.0.2.43"})

    def test_magicdns_recovery_uses_only_private_vpn_addresses_with_the_pinned_key(self):
        device = self.store.pair(pair_data(host="100.64.0.1", local_hostname=" Laptop.My-VPN.ts.net. "))
        attempted_hosts = []

        def runner(candidate, identity, packet):
            attempted_hosts.append(candidate["host"])
            self.assertEqual(candidate["host_key"], device["host_key"])
            return {"exit_code": 0 if candidate["host"] == "100.64.0.2" else 255, "timed_out": False}

        dns = '["8.8.8.8", "192.0.2.42", "fd7a:115c:a1e0::10", "100.64.0.2"]'
        with patch("support_usb.transport.subprocess.check_output", return_value=dns) as lookup:
            result = Service(self.store, runner).diagnose(device["id"], "system")
        self.assertEqual(lookup.call_args.args[0][-1], "laptop.my-vpn.ts.net")
        self.assertEqual(attempted_hosts, ["100.64.0.1", "100.64.0.2"])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(self.store.device(device["id"]), device | {"host": "100.64.0.2"})


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.policy = {"mode": "diagnostics", "expires": 1100}

    def test_diagnostics_ignore_supplied_shell_command(self):
        command, timeout = resolve_command(packet(operation="diagnostic", name="system", command="touch /bad"), self.policy, now=1000)
        self.assertNotIn("touch", command)
        self.assertIn("uname", command)
        self.assertEqual(timeout, 45)

    def test_shell_and_exec_refused_in_diagnostic_mode(self):
        for value in ("id", packet(operation="exec", command="id"), packet(operation="diagnostic", name="id;touch /bad")):
            with self.assertRaises((PermissionError, ValueError)):
                resolve_command(value, self.policy, now=1000)

    def test_expiry_and_maximum_duration(self):
        with self.assertRaises(PermissionError):
            resolve_command(packet(operation="diagnostic", name="system"), self.policy, now=1100)
        command, timeout = resolve_command(packet(operation="exec", command="id", timeout=900), self.policy | {"mode": "assisted"}, now=1090)
        self.assertEqual(timeout, 10)

    def test_malformed_packets_refused(self):
        for value in ("support-usb:!!!", "support-usb:" + "a" * 50001, packet(operation="exec", command="a\0b")):
            with self.assertRaises((ValueError, PermissionError)):
                resolve_command(value, self.policy | {"mode": "assisted"}, now=1000)


class ProcessTests(unittest.TestCase):
    def test_occupied_port_never_opens_browser_with_owner_token(self):
        with tempfile.TemporaryDirectory() as directory, socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            with patch("sys.argv", ["support-usb", "--state", directory, "serve", "--port", str(port), "--open"]), \
                 patch("support_usb.__main__.webbrowser.open") as browser:
                with self.assertRaises(SystemExit):
                    main()
                browser.assert_not_called()

    def test_output_is_bounded_without_blocking_stderr(self):
        result = run_bounded([sys.executable, "-c", "import sys;sys.stdout.write('x'*2000000);sys.stderr.write('y'*2000000)"], 10)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(len(result["stdout"]), 65536)
        self.assertEqual(len(result["stderr"]), 65536)
        self.assertTrue(result["truncated"])

    def test_timeout_returns_without_waiting_for_process(self):
        start = time.monotonic()
        result = run_bounded([sys.executable, "-c", "import time;time.sleep(10)"], .1)
        self.assertTrue(result["timed_out"])
        self.assertLess(time.monotonic() - start, 3)

    def test_ssh_arguments_pin_identity_and_host(self):
        with tempfile.TemporaryDirectory() as directory, patch("support_usb.transport.run_bounded") as execute:
            transport.execute(pair_data(), Path(directory)/"key", {"operation": "diagnostic", "name": "system"})
            args = execute.call_args.args[0]
            for option in ("StrictHostKeyChecking=yes", "IdentityAgent=none", "ClearAllForwardings=yes"):
                self.assertIn(option, args)
            self.assertTrue(args[-1].startswith("support-usb:"))

    def test_usb_export_contains_no_controller_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)/"state"
            destination = Path(directory)/"USB"
            subprocess.run([sys.executable, "-m", "support_usb", "--state", str(state),
                            "export-usb", str(destination), "--controller-ip", "192.0.2.42"],
                           check=True, capture_output=True)
            self.assertTrue((destination/"controller.pub").exists())
            self.assertEqual((destination/"controller.ip").read_text(), "192.0.2.42\n")
            secret = (state/"owner-token").read_bytes()
            for file in destination.rglob("*"):
                if file.is_file():
                    self.assertNotIn(secret, file.read_bytes())
                    self.assertNotIn(b"BEGIN OPENSSH PRIVATE KEY", file.read_bytes())


if __name__ == "__main__":
    unittest.main()

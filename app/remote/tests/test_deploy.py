"""Standalone relay deployment checks. No real SSH or CA requests."""

import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("relay_deploy", ROOT / "deploy/deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


spec = importlib.util.spec_from_file_location("relay_verify", ROOT / "deploy/verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class Standalone(unittest.TestCase):
    def test_endpoint(self):
        self.assertEqual(
            deploy.endpoint("https://RELAY.example.org:443/"),
            ("https://relay.example.org", None),
        )
        self.assertEqual(
            deploy.endpoint("[2001:db8::1]:8443")[0], "https://[2001:db8::1]:8443"
        )
        for bad in (
            "http://host.example",
            "a@b.c",
            "x.y/admin",
            "x.y?debug",
            "example.org:0",
            "1.2.3.456",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                deploy.endpoint(bad)

    def test_ssh(self):
        args, dest = deploy.ssh_command("user@host:2222", "password", None, "socket")
        self.assertEqual(dest, "user@host")
        self.assertIn("2222", args)
        self.assertIn("PubkeyAuthentication=no", args)
        self.assertIn("StrictHostKeyChecking=ask", args)
        args, dest = deploy.ssh_command("alias", "key", __file__, "socket")
        self.assertEqual(dest, "alias")
        self.assertIn("IdentitiesOnly=yes", args)
        for bad in ("-option", "u@-host", "user:pass@host", "host:65536", "a;b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                deploy.ssh_command(bad, "key", None, "socket")

    @unittest.skipUnless(
        (ROOT / "bin/curio-relay").exists(), "build the local relay first"
    )
    def test_loopback(self):
        with tempfile.TemporaryDirectory() as folder:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            origin = f"https://127.0.0.1:{port}"
            binary = ROOT / "bin/curio-relay"
            result = subprocess.check_output(
                [binary, "init", "--origin", origin, "--tls-mode", "self_signed"],
                cwd=folder,
            )
            with subprocess.Popen(
                [binary, "serve"], cwd=folder, stdout=subprocess.DEVNULL
            ) as server:
                try:
                    for _ in range(100):
                        if (Path(folder) / "data/admin.sock").exists():
                            break
                        time.sleep(0.05)
                    state = Path(folder)
                    verify.ready(
                        tomllib.loads((state / "site.toml").read_text()), state
                    )
                    self.assertTrue(verify.identity(state)[0])
                    deploy.check_https(origin, json.loads(result)["fingerprint"])
                    with self.assertRaises(ValueError):
                        deploy.check_https(origin, "0" * 64)
                finally:
                    server.terminate()


if __name__ == "__main__":
    unittest.main()

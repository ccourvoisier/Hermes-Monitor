import hashlib
import json
import os
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch, call

import administration as admin
import collector
import core
import credentials
import remote_update
from viewmodel import console_checks


class Administration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "collector.json"
        self.cfg = dict(home=str(self.root), token="reader-test", update_token="admin-test",
                        port=8765, bind="127.0.0.1", proxy_port=0)
        core.write(self.file, self.cfg)
        self.service = admin.Collector(self.file, self.cfg)
        self.service.cache = dict(schema=1, agents=[], checked_at=core.now())
        self.enterContext(patch.object(remote_update, "STATUS", self.root / "maintenance.json"))

    def change(self, **fields):
        return dict(revision=self.service.revision, settings=dict(self.service.settings, **fields))

    def test_invariants(self):
        for fields in ({"interval": True}, {"interval": 121}, {"check_session": 0},
                       {"require_console": True, "check_session": False},
                       {"log_level": "all"}, {"token": "another"}, {"port": 9000},
                       {"bind": "0.0.0.0"}, {"home": "../other"}, {"home": "//example/share"}):
            with self.subTest(fields=fields), self.assertRaises(admin.RequestError):
                self.service.apply("config", self.change(**fields))
        self.assertEqual(core.read(self.file), self.cfg)

    def test_failed_probe_and_write_keep_old_configuration(self):
        cached = self.service.cache
        for target in ("probe", "write"):
            obj = self.service if target == "probe" else admin
            with patch.object(obj, target, side_effect=OSError()), self.assertRaises(admin.RequestError):
                self.service.execute("config", self.change(interval=60), "local")
            self.assertEqual(core.read(self.file), self.cfg)
            self.assertIs(self.service.cache, cached)
            self.assertEqual(self.service.settings["interval"], 20)

    def test_home_and_persisted_restore(self):
        new = self.root / "new"
        new.mkdir()
        (new / "config.yaml").touch()
        with patch.object(Path, "home", return_value=self.root.parent):
            (self.root / "cron").mkdir()
            self.service.apply("config", self.change(home=str(new)))
            service = admin.Collector(self.file, core.read(self.file))
            self.assertEqual(service.settings["home"], str(new))
            service.apply("restore", {"revision":service.revision})
            self.assertEqual(service.settings["home"], str(self.root))
            self.assertNotIn("token", core.read(self.file)["previous_settings"])

    def test_disabled_probes(self):
        with patch("core.gateway") as gateway, patch("core.jobs") as jobs, patch("core.console_status") as session:
            result = core.snapshot(self.root, check_gateway=False, check_cron=False, check_session=False)
            gateway.assert_not_called()
            jobs.assert_not_called()
            session.assert_not_called()
            self.assertEqual(result["agents"][0]["level"], "idle")
            self.assertEqual(result["console_session"]["state"], "disabled")

    def test_remote_console_policy(self):
        self.service.apply("config", self.change(require_console=True))
        records = {"VM": {"data": self.service.status(True)}}
        self.assertIn("VM", console_checks(records, {"hosts":[{"name":"VM"}]}))

    def test_restart_uses_only_fixed_task(self):
        with patch.object(remote_update, "scheduled") as scheduled, patch("remote_update.time.sleep"):
            self.assertEqual(self.service.execute("restart", None, "local")[0], 202)
            with self.assertRaises(admin.RequestError):
                self.service.execute("config", self.change(interval=40), "local")
            self.assertEqual(remote_update.run(), 0)
            self.assertEqual(scheduled.call_args_list, [
                call("/Run", "/TN", remote_update.TASK),
                call("/End", "/TN", remote_update.COLLECTOR),
                call("/Run", "/TN", remote_update.COLLECTOR)])
            self.assertEqual(remote_update.update_status()["action"], "restart")

    def test_distinct_tokens(self):
        self.cfg["update_token"] = self.cfg["token"]
        with self.assertRaises(ValueError):
            collector.make_handler(self.service)

    def test_bounded_journal(self):
        for _ in range(210):
            self.service.record("refresh")
        self.assertEqual(len(core.read(self.service.journal)), 200)
        self.assertEqual(len(self.service.diagnostics()["events"]), 50)

    def test_pinned_https(self):
        cert, key = self.root / "cert.pem", self.root / "cert.key"
        with patch.multiple(collector, CERT=cert, KEY=key, CONFIG=self.root/"setup.json",
                            DATA=self.root, protect_config=lambda cfg:cfg, info=lambda:None), \
                patch("builtins.input", return_value=""):
            collector.setup()
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        server = collector.ThreadingHTTPServer(("127.0.0.1", 0), collector.make_handler(self.service))
        self.addCleanup(server.server_close)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = "https://127.0.0.1:" + str(server.server_port)
        reader, writer = self.cfg["token"], self.cfg["update_token"]
        def command(op, body=None):
            return core.remote_admin(url, writer, pin, op, body)
        status = core.remote(url, reader, pin)
        self.assertIn("config", status["admin_capabilities"])
        self.assertNotIn("account", status)
        self.assertNotIn("settings", status)
        with self.assertRaisesRegex(ValueError, "401"):
            core.remote(url, writer, pin)
        with self.assertRaisesRegex(ValueError, "empreinte|fingerprint"):
            core.remote_admin(url, writer, "0"*64, "diagnostics")
        with self.assertRaisesRegex(ValueError, "refusé"):
            core.remote_admin(url, reader, pin, "config", self.change(interval=30))
        with self.assertRaises(ValueError):
            command("restart", {"unexpected": True})
        with self.assertRaises(ValueError):
            command("config", {"large": "a"*9000})
        change = self.change(interval=40, check_cron=False)
        updated = command("config", change)
        self.assertEqual(updated["settings"]["interval"], 40)
        self.assertEqual(core.read(self.file)["token"], reader)
        with self.assertRaisesRegex(ValueError, "modifiée"):
            command("config", change)
        restored = command("restore", {"revision":updated["revision"]})
        self.assertEqual(restored["settings"]["interval"], 20)
        self.assertTrue(command("refresh")["checked_at"])
        info = command("diagnostics")
        for secret in (writer, reader):
            self.assertNotIn(secret, json.dumps([status, info, self.service.events]))
        with patch("administration.request_update", return_value=True) as request:
            self.assertTrue(core.remote_update(url, writer, pin)["accepted"])
            request.assert_called_once_with("update")

    @unittest.skipUnless(os.name=="nt", "Windows DPAPI")
    def test_user_dpapi_roundtrip(self):
        saved = credentials.protect_config(self.cfg)
        for key in ("token", "update_token"):
            self.assertNotEqual(saved[key], self.cfg[key])
            self.assertEqual(credentials.reveal(saved[key]), self.cfg[key])
        self.assertEqual(credentials.protect_config(saved), saved)
        self.assertEqual(credentials.reveal(self.cfg["token"]), self.cfg["token"])

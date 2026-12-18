"""The production monitoring engine also runs on the test host with no GUI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import core
from incidents import IncidentStore
from supervision import Engine, ServiceView
import remote_update
from windows_session import service_console
import worker

VM = "Remote"
ROOT = Path(__file__).resolve().parents[1]
SECRET = "dpapi:v1:test-fixture"


class Inline:
    def __init__(self, target, daemon):
        self.start = target


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(local=False, hosts=[dict(name=VM, require_console=True, token=SECRET)],
                        interval=30, slack=dict(enabled=True, hosts=[VM], events=["console","offline"],
                                              hook=SECRET, delay=60, recovery=True, reminder=1))
        core.write(self.root / "settings.json", self.cfg)
        self.view = ServiceView(self.root)
        self.view.marker.touch()
        self.clock = self.enterContext(patch("time.monotonic",return_value=0))
        self.send = self.enterContext(patch("slack_alerts.post",return_value=("",1)))
        self.fetch = self.enterContext(patch("supervision.fetch_all"))
        self.enterContext(patch("slack_alerts.threading.Thread",Inline))
        self.start_engine()

    def start_engine(self):
        self.engine = Engine(self.root)
        self.addCleanup(self.engine.journal.db.close)

    def cycle(self, offset, state="no_console"):
        self.fetch.return_value = {VM:dict(data=dict(console_session=dict(state=state), agents=[]))}
        self.clock.return_value = offset
        self.engine.cycle()
        self.engine.cycle()

    def test_logon_screen_alert_without_widget_then_reboot_and_recovery(self):
        self.cycle(0)
        self.cycle(30)
        self.send.assert_not_called()
        self.cycle(60)
        self.assertIn("Aucune session console", self.send.call_args.args[1])
        self.assertEqual(self.send.call_count,1)
        self.engine.journal.db.close()
        self.start_engine()
        self.cycle(65)
        self.assertEqual(self.send.call_count,1)
        self.cycle(100,"ready")
        self.assertIn("Résolu",self.send.call_args.args[1])
        self.assertEqual(self.send.call_count,2)
        self.assertNotIn(SECRET,self.view.path.read_text())
        self.assertNotIn(SECRET,str(list(self.engine.journal.db.iterdump())))
        self.assertEqual(self.engine.journal.history("incidents")[0]["reason"],"Résolu")

    def test_live_config_maintenance_and_ack_across_connections(self):
        ui = IncidentStore(self.root / "incidents.sqlite3")
        self.addCleanup(ui.db.close)
        ui.maintenance(VM, 30)
        self.cycle(0)
        self.cycle(60)
        self.send.assert_not_called()
        ui.reload()
        ui.acknowledge(ui.active[VM,"console"]["id"])
        ui.maintenance(VM,0)
        self.cycle(90)
        self.cycle(150)
        self.assertIn((VM,"console"),self.engine.journal.acked)
        self.send.assert_not_called()
        self.cfg["hosts"] = []
        core.write(self.root/"settings.json", self.cfg)
        modified = time.time() + 1
        os.utime(self.root/"settings.json",(modified,modified))
        self.fetch.return_value = {}
        self.engine.cycle()
        ui.reload()
        self.assertFalse(ui.active)
        self.assertEqual(ui.history("incidents")[0]["reason"],"Suivi arrêté")

    def test_heartbeat_refresh_and_removal(self):
        self.cycle(0)
        self.assertEqual(self.view.poll()["records"][VM]["data"]["console_session"]["state"],"no_console")
        self.assertTrue(self.view.enabled)
        self.assertFalse(self.view.stale)
        self.view.refresh()
        self.cycle(1,"locked")
        self.assertEqual(self.fetch.call_count,2)
        self.assertEqual(self.view.poll()["records"][VM]["data"]["console_session"]["state"],"locked")
        self.cycle(10)
        self.assertIsNone(self.view.poll())
        os.utime(self.view.path,(100,100))
        self.clock.return_value=12
        self.assertIsNone(self.view.poll())
        self.assertTrue(self.view.stale)
        self.view.marker.unlink()
        self.clock.return_value=14
        self.view.poll()
        self.assertFalse(self.view.enabled)

    def test_no_service_post_after_settings_changed_during_collection(self):
        def sample(cfg):
            path = self.root / "settings.json"
            os.utime(path, (100,100))
            return {VM:{"error":"offline"}}
        self.fetch.side_effect = sample
        self.engine.cycle()
        self.assertFalse(self.engine.journal.active)
        self.send.assert_not_called()

    def test_service_restart_does_not_run_an_interactive_task(self):
        with patch.dict(os.environ,HERMES_MONITOR_WORKER="VM"), patch.object(remote_update,"STATUS",self.root/"job.json"), \
                patch.object(remote_update,"scheduled") as scheduled:
            self.assertTrue(remote_update.request_update("restart"))
            self.assertFalse(remote_update.request_update("update"))
            self.assertEqual(remote_update.run(supervised=True),0)
            self.assertEqual(remote_update.update_status()["state"],"success")
            scheduled.assert_not_called()

    def test_service_update_without_logged_in_user(self):
        with patch.dict(os.environ,HERMES_MONITOR_WORKER="VM"), patch.object(remote_update,"STATUS",self.root/"job.json"), \
                patch.object(remote_update,"DATA",self.root), patch.object(remote_update,"LOG",self.root/"test.log"), \
                patch.object(remote_update,"scheduled") as scheduled, patch("updater.validate_repo"), \
                patch("updater.git",return_value="") as git, patch("updater.check_update",return_value=("v1","a"*40)), \
                patch("remote_update.subprocess.run") as execute:
            self.assertTrue(remote_update.request_update("update"))
            self.assertEqual(remote_update.run(supervised=True),0)
            git.assert_called_with("merge","--ff-only","a"*40,timeout=60)
            self.assertEqual(execute.call_count,2)
            scheduled.assert_not_called()

    def test_service_session_must_be_fresh(self):
        now=time.time()
        ticks=int((now + 11644473600)*10_000_000)
        for value in ("no_console","ready","locked","not_console","wrong_user","inactive"):
            self.assertEqual(service_console(f"{ticks}|{value}",now),value)
            self.assertEqual(service_console(f"{ticks}|{value}",now+30),"unknown")
        for value in ("","bad|ready","1|ready",f"{ticks}|invalid"):
            self.assertEqual(service_console(value,now),"unknown")

    def test_invalid_user_secrets_fail_validation(self):
        with patch.object(worker,"DATA",self.root),patch.object(worker,"reveal",side_effect=OSError()):
            with self.assertRaises(OSError):
                worker.validate_profile("PC")
            core.write(self.root/"collector.json", {"token":"plaintext"})
            with self.assertRaises(ValueError):
                worker.validate_profile("VM")


class ServiceIntegration(unittest.TestCase):
    def test_pinned_service_status_console_transition_and_remote_restart(self):
        import collector
        import hashlib
        import ssl
        import threading
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            config, cert, key = base/"collector.json", base/"collector.pem", base/"collector.key"
            created = threading.Event()
            def initial(instance):
                instance.cache = dict(schema=1, agents=[], checked_at=core.now(),
                                      console_session={"state":"no_console"})
                self.instance = instance
                created.set()
            def bind(*args):
                self.server = server_type(*args)
                return self.server
            server_type = collector.ThreadingHTTPServer
            with patch.multiple(collector, DATA=base, CONFIG=config, CERT=cert, KEY=key,
                                ThreadingHTTPServer=bind, protect_config=lambda cfg:cfg,info=lambda:None), \
                    patch("builtins.input",return_value=""),patch.object(collector.Collector,"poll",initial), \
                    patch.dict(os.environ,HERMES_MONITOR_WORKER="VM"), \
                    patch.object(remote_update,"STATUS",base/"job.json"),patch.object(remote_update,"scheduled") as legacy, \
                    patch("slack_alerts.post",return_value=("",1)) as send:
                collector.setup()
                core.write(config,dict(core.read(config),port=0,token="test-read",update_token="test-admin"))
                pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
                server_thread = threading.Thread(target=collector.serve,daemon=True)
                server_thread.start()
                self.assertTrue(created.wait(5))
                url = "https://127.0.0.1:" + str(self.server.server_address[1])
                host = dict(name=VM,url=url,pin=pin,token="test-read",require_console=True)
                cfg = dict(local=False,hosts=[host],slack=dict(enabled=True,hosts=[VM],events=["console"],
                            delay=0,hook=SECRET,recovery=True))
                core.write(base/"settings.json",cfg)
                engine = Engine(base)
                try:
                    engine.cycle()
                    self.assertTrue(engine.records[VM]["data"]["service_mode"])
                    self.assertIn((VM,"console"),engine.journal.active)
                    for i in range(50):
                        if engine.slack.finish():
                            break
                        time.sleep(.02)
                    self.assertEqual(send.call_count,1)
                    self.instance.cache["console_session"]["state"]="ready"
                    engine.next_poll = engine.slack.retry_after = 0
                    engine.cycle()
                    self.assertFalse(engine.journal.active)
                    for i in range(50):
                        if engine.slack.finish():
                            break
                        time.sleep(.02)
                    self.assertEqual(send.call_count,2)
                    with self.assertRaises(core.TokenRejected):
                        core.remote_admin(url,"test-read",pin,"restart")
                    self.assertTrue(core.remote_admin(url,"test-admin",pin,"restart")["accepted"])
                    server_thread.join(8)
                    self.assertFalse(server_thread.is_alive())
                    self.assertEqual(remote_update.update_status()["state"],"success")
                    legacy.assert_not_called()
                finally:
                    if server_thread.is_alive():
                        self.server.shutdown()
                        server_thread.join(3)
                    engine.journal.db.close()

    def test_no_widget_required(self):
        cmd = "import supervision,worker,collector,sys; assert not any(m.startswith('PySide6') for m in sys.modules)"
        subprocess.run([sys.executable,"-c",cmd],cwd=ROOT,check=True,timeout=20)

    def test_widget_passive_then_legacy(self):
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        from PySide6.QtWidgets import QApplication
        from monitor import Monitor
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d,patch("monitor.DATA",Path(d)),patch("monitor.QTimer.singleShot"), \
                patch("monitor.QSystemTrayIcon.show"),patch("monitor.read",return_value={}),patch("monitor.write"), \
                patch("monitor.fetch_all") as probe,patch("monitor.QSystemTrayIcon.showMessage"):
            base=Path(d)
            (base/"pc-service.enabled").touch()
            core.write(base/"pc-status.json",dict(version="0.6.0",sampled=time.time(),sequence="one",
                                                  records={"LOCAL":{"data":{"agents":[],"hermes_found":True}}}))
            w=Monitor()
            w.timer.stop()
            w.release_timer.stop()
            try:
                with patch.object(w.journal,"observe") as track,patch.object(w.slack,"observe") as send:
                    w.tick()
                    self.assertIn("LOCAL",w.records)
                    probe.assert_not_called()
                    send.assert_not_called()
                    track.assert_not_called()
                    os.utime(w.service.path,(100,100))
                    w.service.next_check=0
                    w.tick()
                    self.assertFalse(w.records)
                    self.assertTrue(w.service.stale)
                    w.service.marker.unlink()
                    w.service.next_check=0
                    with patch("monitor.threading.Thread", Inline):
                        w.tick()
                        probe.assert_called_once()
            finally:
                w.exiting=True
                w.close()

    @unittest.skipUnless(os.name=="nt","Windows 64-bit .NET Framework")
    def test_windows_host_and_installer(self):
        framework = Path(os.environ["SystemRoot"])/"Microsoft.NET"/"Framework64"/"v4.0.30319"
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"ServiceHost.exe"
            subprocess.run([str(framework/"csc.exe"),"/nologo","/target:exe","/platform:x64",
                            "/reference:System.ServiceProcess.dll","/reference:Microsoft.CSharp.dll",
                            "/out:"+str(exe),str(ROOT/"ServiceHost.cs")],check=True,timeout=40)
            state = subprocess.check_output([str(exe),"Check","VGVzdA=="],text=True,timeout=15).strip()
            self.assertIn(state,("no_console","wrong_user","unknown","inactive","not_console","locked","ready"))
            for role in ("PC","VM"):
                result = subprocess.check_output(["powershell.exe","-NoProfile","-NonInteractive","-File",
                        str(ROOT/"Manage-Service.ps1"),"-Role",role,"-Action","Status"],timeout=40)
                self.assertIn(b"HermesMonitor",result)
